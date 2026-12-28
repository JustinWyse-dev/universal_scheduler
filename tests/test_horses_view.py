"""Program schedules > Equestrian > Horses (views/horses_view.py): a row per horse with its week and its state in
words, Mark out and Back to work through the same store calls Assignments made, older reasons said in today's words,
and a horse that is out never offered. Invented horses and the committed sample only, data/raw/ pointed at an empty
folder and the clock pinned."""
from __future__ import annotations

import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, planning, store
from roundup.store import Store
from roundup.views import horses_view

from .test_pages import errors, run_page
from .test_todo import _store

NOW = datetime(2026, 12, 15, 9, 0)  # Tue Dec 15, 2026: inside the sample's session sheet
TUE = date(2026, 12, 22)
PM = "Program manager"


def _plans(*blocks, horses=()) -> planning.Plans:
    return planning.Plans(horse_unavailable=pd.DataFrame(list(blocks)), horses=pd.DataFrame(list(horses)))


def _block(i, horse, first, last, reason):
    return {"id": i, "horse": horse, "first_day": first, "last_day": last, "reason": reason}


# ---------------------------------------------------------------------------
# The reasons: today's five, and the older words a saved row may hold
# ---------------------------------------------------------------------------
def test_the_reasons_are_todays_five_and_older_rows_read_in_them():
    assert store.HORSE_REASONS == ("Resting", "Farrier", "Vet", "Out of work", "Other")
    assert horses_view.reason_words("Rest day") == "Resting"
    assert horses_view.reason_words("Vet or farrier") == "Vet"
    assert horses_view.reason_words("Retiring") == "Out of work"
    for word in store.HORSE_REASONS:
        assert horses_view.reason_words(word) == word


def test_an_old_rest_day_row_reads_resting():
    plans = _plans(_block(1, "Comet", "2026-12-21", "2026-12-24", "Rest day"))
    assert horses_view.state_words(plans, "Comet", "active", TUE) == "Resting until Thu Dec 24"
    [b] = horses_view.blocks_for(plans, "Comet", TUE)
    assert b["reason"] == "Resting"


# ---------------------------------------------------------------------------
# The state in words, with its dates
# ---------------------------------------------------------------------------
def test_each_state_says_its_dates():
    plans = _plans(_block(1, "Comet", "2026-12-22", "2026-12-22", "Farrier"),
                   _block(2, "Dusty", "2026-12-28", "2026-12-28", "Vet"),
                   _block(3, "Pepper", "2027-01-04", "2027-01-20", "Out of work"),
                   _block(4, "Biscuit", "2026-12-01", "2026-12-10", "Resting"),  # over before the day shown
                   horses=[{"id": 1, "name": "Willow", "status": "retired", "daily_limit": 3, "weekly_limit": 10}])
    assert horses_view.state_words(plans, "Comet", "active", TUE) == "Farrier Tue Dec 22"
    assert horses_view.state_words(plans, "Dusty", "active", TUE) == "Working · Vet Mon Dec 28"
    assert horses_view.state_words(plans, "Pepper", "active", TUE) == "Working · Out of work from Jan 4"
    assert horses_view.state_words(plans, "Pepper", "active", date(2027, 1, 5)) == "Out of work until Wed Jan 20"
    assert horses_view.state_words(plans, "Biscuit", "active", TUE) == "Working"
    assert horses_view.state_words(plans, "Willow", "retired", TUE) == "Retired"
    # Far off: not said beside Working
    assert horses_view.state_words(plans, "Pepper", "active", date(2026, 12, 1)) == "Working"


def test_the_week_against_its_limit_in_words():
    assert horses_view.load_words(9, 4, 12) == "9 of 12 lessons this week · at most 4 a day"
    assert horses_view.load_words(14, 4, 12) == "14 of 12 lessons this week, over its limit · at most 4 a day"
    assert horses_view.load_words(1, None, None) == "1 lesson this week"
    assert "rb-horse-over" in horses_view.bar_html(14, 12) and "rb-horse-over" not in horses_view.bar_html(9, 12)
    assert 'aria-hidden' in horses_view.bar_html(9, 12) and horses_view.bar_html(3, None) == ""


# ---------------------------------------------------------------------------
# d. Farrier for a day shows "Farrier" with the date, through the same store call
# ---------------------------------------------------------------------------
def test_marking_a_horse_out_for_the_farrier_is_the_store_call_assignments_made(monkeypatch):
    import streamlit as st

    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    ctx = SimpleNamespace(store=db, view=SimpleNamespace(role=PM))
    said = []
    from roundup.views import assign
    monkeypatch.setattr(assign, "note", lambda text, where, ok=True: said.append((text, where, ok)))
    monkeypatch.setattr(st, "session_state", {})
    horses_view._mark_out(ctx, "Comet", (TUE, TUE, "Farrier"))
    rows = db.rows("horse_unavailable")
    assert rows[["horse", "reason", "created_by_role"]].values.tolist() == [["Comet", "Farrier", PM]]
    assert str(rows.iloc[0]["first_day"])[:10] == str(rows.iloc[0]["last_day"])[:10] == "2026-12-22"
    assert db.rows("audit_log").iloc[-1]["role"] == PM
    assert said[-1][2] and "Comet marked out (farrier, Tue Dec 22)" in said[-1][0]
    plans = planning.Plans.from_store(db)
    assert horses_view.state_words(plans, "Comet", "active", TUE) == "Farrier Tue Dec 22"
    assert planning.horse_out(plans, "Comet", TUE) == "Farrier"
    # Back to work: the same remove, and the horse works again
    [b] = horses_view.blocks_for(plans, "Comet", TUE)
    horses_view._back(ctx, b["id"], "Comet", "Tue Dec 22")
    assert db.rows("horse_unavailable").empty
    assert horses_view.state_words(planning.Plans.from_store(db), "Comet", "active", TUE) == "Working"
    # A role without the horses right is told, and nothing is saved
    staff = SimpleNamespace(store=db, view=SimpleNamespace(role="Staff member"))
    horses_view._mark_out(staff, "Comet", (TUE, TUE, "Vet"))
    assert db.rows("horse_unavailable").empty and said[-1][2] is False


# ---------------------------------------------------------------------------
# The tab on the sample: a row per horse, Mark out for the roles with the right, the old reason in today's words
# ---------------------------------------------------------------------------
@pytest.fixture
def page(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: NOW.date())
    return lambda role="Program manager", **query: run_page(monkeypatch, "programs", role,
                                                            {"cal": "equestrian", "tab": "horses", **query})


def _horse_rows(at) -> dict[str, str]:
    """{horse: its row's words} from the Horses rows."""
    out = {}
    for m in at.markdown:
        name = re.search(r"<p class='rb-horse-name'>([^<]*)</p>", m.value)
        if name:
            out[name.group(1)] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.value)).replace("\u00a0", " ").strip()
    return out


def test_the_horses_tab_draws_a_row_per_horse_and_marks_one_out(page):
    at = page(day="2026-12-15")
    assert errors(at) == []
    assert at.session_state["prog_tab_equestrian"] == "Horses"
    rows = _horse_rows(at)
    snap = data.load_snapshot("sample")
    roster = set(snap.resources.loc[snap.resources["resource_type"] == "horse", "name"])
    assert rows and set(rows) <= roster | set(planning.Plans.from_store(_store(at)).horses.get("name", []))
    assert all("lessons this week" in r or "lesson this week" in r for r in rows.values())
    horse = sorted(rows)[0]
    # Mark out: From, To and Why in its pop-over, then the one button; the row says it at once
    at.selectbox(key=horses_view._key(horse, "why")).select("Farrier")
    at.date_input(key=horses_view._key(horse, "from")).set_value(date(2026, 12, 15))
    at.date_input(key=horses_view._key(horse, "to")).set_value(date(2026, 12, 15))
    at.button(key=horses_view._key(horse, "go")).click().run()
    assert errors(at) == []
    assert _horse_rows(at)[horse].endswith("Farrier Tue Dec 15")
    blocks = _store(at).rows("horse_unavailable")
    assert ((blocks["horse"] == horse) & (blocks["reason"] == "Farrier")).any()
    # Back to work on that block takes it away
    mine = blocks[(blocks["horse"] == horse) & (blocks["reason"] == "Farrier")]
    at.button(key=horses_view._key(horse, f"back-{int(mine.iloc[-1]['id'])}")).click().run()
    assert errors(at) == []
    assert not ((_store(at).rows("horse_unavailable")["horse"] == horse)
                & (_store(at).rows("horse_unavailable")["reason"] == "Farrier")).any()


def test_a_staff_member_sees_the_states_and_no_mark_out(page):
    at = page("Staff member", day="2026-12-15")
    assert errors(at) == []
    assert _horse_rows(at)
    assert not [b for b in at.button if str(b.key or "").startswith("horse")]
    assert "Add a horse, or change limits" not in [e.label for e in at.expander]


# ---------------------------------------------------------------------------
# A horse that is out is never offered (Fill this booking, the Assign form's Horse picker and the ready-made fixes)
# ---------------------------------------------------------------------------
def test_a_horse_that_is_out_is_never_offered(page):
    from roundup.views import assign, fill

    at = page(day="2026-12-15")
    assert errors(at) == []
    db = _store(at)
    snap = data.load_snapshot("sample")
    lessons = snap.events[(snap.events["source"] == "equestrian_schedule")
                          & (snap.events["start"].dt.date == date(2026, 12, 16))]
    lesson = next(e for e in lessons.to_dict("records") if e.get("equipment"))

    def ctx():
        return SimpleNamespace(plans=planning.Plans.from_store(db), snap=snap,
                               view=SimpleNamespace(role=PM, programs=[]),
                               by_id={e["event_id"]: e for e in snap.events.to_dict("records")}, events=snap.events,
                               resource_name=lambda r: r, staff_name=lambda s: s)

    def offered() -> list[str]:
        return [c["value"] for c in fill._everyone(ctx(), lesson, {"kind": "horse", "replaces": ""})]

    def listed() -> list[str]:
        """Every horse the Assign form's Horse picker lists, the ones booked then too (Someone or something else,
        and Change this booking's Horses)."""
        return assign._resource_options(ctx(), lesson, "horse")[0]

    before, every = offered(), listed()
    assert before  # some horse is free then
    out = before[0]
    db.add("horse_unavailable", PM, f"{out} out", horse=out, first_day=date(2026, 12, 16),
           last_day=date(2026, 12, 16), reason="Vet", created_by_role=PM)
    after = offered()
    assert out not in after and set(after) == set(before) - {out}
    # The picker never lists it either, not even last; every other horse stays in it
    assert out in every and out not in listed() and set(listed()) == set(every) - {out}
    assert planning.horse_out(planning.Plans.from_store(db), out, date(2026, 12, 16)) == "Vet"


def test_a_lesson_booked_on_a_horse_that_is_out_offers_find_a_horse_in_its_place(page):
    """The sample plants a horse out on Dec 15 that is still booked for a lesson: the Day sheet's Still to fill says
    so as a conflict and Find a horse opens Fill this booking with that horse to replace."""
    from roundup.views import assign

    at = page(tab="day-sheet", day="2026-12-15")
    assert errors(at) == []
    said = " ".join(m.value for m in at.markdown).replace("\u00a0", " ")
    found = re.search(r"⚠︎ Conflict: (\w+) is out \(vet\)", said)
    assert found, "no out horse said"
    horse = found.group(1)
    [find] = [b for b in at.button if str(b.key or "").startswith("eq_day_find_horse_")]
    assert find.label == "Find a horse"
    find.click().run()
    assert errors(at) == []
    opened = at.session_state[assign.ASSIGN]
    assert opened["kind"] == "horse" and opened["replaces"] == horse
