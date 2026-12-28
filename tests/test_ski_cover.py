"""Who could cover a ski lesson wherever Roundup suggests people (views/ski_cover.py, and the ski= keyword of
fixes.py and offers.py): Details, Open needs' Who could cover and its ?cover= address, the Someone called out page,
Conflicts' ways to fix it, Details' best fit and Offer this shift.

On the committed sample (invented people), with the day and Utah's clock pinned to 7 AM on Wednesday, December 16,
2026: the seed's call-out is that morning's snowboard lesson (sample_data.SKI_SEED), the Deer Valley booking that
isn't on the ski sheet (AUD-01) starts at 1 PM the next day, 30 hours out. The plants are found by what they are,
never by their ids."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import catalog, data, fixes, needs, offers, people, planning, skiaudit, skicover, store, ui
from roundup import config as C
from roundup.sample_data import SKI_SEED, SKI_UNMAPPED
from roundup.views import assign, callout, fill
from roundup.views import needs as needs_view
from roundup.views import ski_cover
from tests.test_needs import needs_page  # noqa: F401 (a fixture: Open needs, or another page, as a role)
from tests.test_pages import RUNNER, errors

TODAY = date(2026, 12, 16)          # a Wednesday in the invented sample's second week
NOW = datetime(2026, 12, 16, 7, 0)  # before the day's first lesson
PM = "Program manager"
SKI_RUNNER = RUNNER.replace("page_runner.py", "ski_cover_runner.py")
# A list's heading: "Same resort · 2 people" (ski_cover._head), its spaces as drawn.
HEADS = re.compile(r"<div class='rb-agenda-day'>(.*?)([ \u00a0])<span class='rb-muted'>·([ \u00a0])(.*?)</span>")
COMBINING = re.compile(r"combin|merg|join|together|share|pair|same group|one lesson|put .* with", re.I)


@pytest.fixture(autouse=True)
def pinned(monkeypatch, tmp_path):
    """Sample data only (data/raw/ pointed at an empty folder), at 7 AM on Wednesday, December 16."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


def _context(role: str = PM) -> ui.Context:
    """The sample as `role` sees it, with Roundup's store seeded from the sample (as a page's run has it)."""
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role), TODAY, db, plans, db.version())


@pytest.fixture
def w() -> SimpleNamespace:
    ctx = _context()
    return SimpleNamespace(ctx=ctx, ski=skicover.inputs(ctx.snap), events=ctx.snap.events, staff=ctx.snap.staff)


@pytest.fixture
def ski_app(monkeypatch):
    """tests/apps/ski_cover_runner.py, drawing `mode` for one lesson or booking as `role` (the choice stays in the
    environment for the whole test, so a click's run draws the same)."""
    def run(mode: str, event_id: str = "", booking: str = "", role: str = PM) -> AppTest:
        monkeypatch.setenv("ROUNDUP_SKI_COVER", mode)
        monkeypatch.setenv("ROUNDUP_SKI_EVENT", event_id)
        monkeypatch.setenv("ROUNDUP_SKI_BOOKING", booking)
        at = AppTest.from_file(SKI_RUNNER, default_timeout=180)
        at.session_state["view_role"] = role
        at.run()
        return at
    return run


def _plain(text: str) -> str:
    """Text as read: entities undone, no-break spaces as spaces, word joiners gone."""
    return html.unescape(text).replace("\u00a0", " ").replace("\u2060", "")


def _texts(at, main: bool = False) -> str:
    where = at.main if main else at
    return " ".join([m.value for m in where.markdown] + [c.value for c in where.caption])


def _heads(markdown) -> list[tuple[str, str]]:
    """Every list heading in these markdown elements, as read: (its words, its count)."""
    return [(_plain(h[0]), _plain(h[3])) for m in markdown for h in HEADS.findall(m.value)]


def _db(at) -> store.Store:
    """The sample store the page's runs read and write (ui.open_store: the shared copy, fresh for each test)."""
    return at.session_state["_rb_store_sample"]


def _need(ev) -> dict:
    """Open needs' need for a lesson with no instructor, as its What needs people list has it."""
    return {"event_id": ev["event_id"], "title": ev["title"], "start": ev["start"], "end": ev["end"],
            "program_code": "SKI", "kind": "instructor", "count": 1}


# ---------------------------------------------------------------------------
# The plants, found by what they are
# ---------------------------------------------------------------------------
def _sheet_lessons(w) -> list:
    return [e for e in w.ctx.by_id.values() if skicover.is_sheet_lesson(e, w.ski)]


def _callout(w) -> dict:
    """The seed's call-out: the instructor said they can't make Wednesday morning's lesson, and nobody is on it."""
    plant = SKI_SEED["callout"]
    found = [e for e in _sheet_lessons(w) if plant["instructor"] in planning.declined_by(e)
             and e["start"].date() == TODAY and skicover.spec_of(e, w.ski)["half"] == plant["half"]]
    assert len(found) == 1, found
    assert w.ctx.status(found[0]).rule_id == "need_instructor"
    return found[0]


def _with_problem(w, rule: str, *, ready: bool | None = None) -> dict:
    """A sheet lesson the must-rule `rule` holds against (a problem Roundup could check)."""
    for e in sorted(_sheet_lessons(w), key=lambda e: (e["start"], e["event_id"])):
        if ready is not None and (w.ctx.status(e).rule_id == "") != ready:
            continue
        if any(p.rule == rule and not p.cant_check for p in ski_cover.problems(w.ctx, e)):
            return e
    raise AssertionError(f"no sheet lesson has a {rule} problem")


def _unmapped(w) -> dict:
    """A lesson in the discipline the rules catalog leaves unmapped on purpose."""
    return next(e for e in _sheet_lessons(w) if skicover.spec_of(e, w.ski)["discipline"] == SKI_UNMAPPED)


def _not_on_sheet_at_dv(w) -> str:
    """The Salesforce ski booking at Deer Valley with no row on the ski sheet (AUD-01) the day after the pinned
    day: the Audit links it to ./needs?cover=<its key>."""
    first = TODAY - timedelta(days=TODAY.weekday())
    found = skiaudit.for_snapshot(w.ctx.snap, first, first + timedelta(days=6), events=w.events, now=NOW)
    keys = set(skiaudit.rows_for(found, "AUD-01")["booking_key"]) - {""}
    books = w.ctx.snap.ski_bookings
    hit = books[books["booking_key"].isin(keys) & (books["resort"] == C.SKI_DV_CODE)
                & (books["date"] == (TODAY + timedelta(days=1)).isoformat())]
    assert len(hit) == 1, hit
    return str(hit.iloc[0]["booking_key"])


def _not_checked_off(w, ev) -> set[str]:
    """Everyone on staff (never a volunteer) the check-offs say isn't checked off for this lesson."""
    discipline = skicover.spec_of(ev, w.ski)["discipline"]
    staff = w.staff[w.staff["role"] != "volunteer"]
    return {s for s in staff["staff_id"] if skicover.checked_off(s, discipline, w.ski) is False}


def _put_on(found: list[fixes.Fix], lessons: dict) -> list[str]:
    """Who the fixes put on one of these sheet lessons (a swap's or an add's person)."""
    return [r["value"] for f in found for r in f.rows if r["event_id"] in lessons and r["kind"] == "staff"]


def _ski_hits(w) -> list[tuple[dict, dict]]:
    """Every conflict or check on a sheet lesson: (the hit, {event id: the lesson} for its sheet lessons)."""
    v = w.ctx.violations
    out = []
    for hit in v[v["severity"].isin(["conflict", "check"])].sort_values("date").to_dict("records"):
        lessons = {e: w.ctx.by_id[e] for e in hit["event_ids"]
                   if e in w.ctx.by_id and skicover.is_sheet_lesson(w.ctx.by_id[e], w.ski)}
        if lessons:
            out.append((hit, lessons))
    return out


def _unchecked(w, people: list[str], lessons: dict) -> set[str]:
    return set(people) & set().union(*(_not_checked_off(w, e) for e in lessons.values()))


# ---------------------------------------------------------------------------
# The lists
# ---------------------------------------------------------------------------
def test_the_call_out_has_three_ordered_lists_with_counts(w, ski_app):
    ev = _callout(w)
    found = skicover.cover_lists(ski_cover.spec_of(w.ctx, ev), w.events, w.staff, w.ctx.plans, w.ski)
    assert found.same_resort and found.resort_change and found.call_list and not found.cant_check
    at = ski_app("panel", ev["event_id"])
    assert errors(at) == []
    heads = _heads(at.main.markdown)
    assert heads[:3] == [(ski_cover.LIST_WORDS[n], ui.plural(len(getattr(found, n)), "person", "people"))
                         for n in skicover.LISTS]
    # A narrow pop-up wraps after the "·" ("Same resort ·" over "2 people"): never a line that starts with "·",
    # never a count without its noun.
    drawn = [h for m in at.main.markdown for h in HEADS.findall(m.value)]
    assert drawn and all(h[1] == ui.NBSP and h[2] == " " and " " not in h[3] for h in drawn), drawn
    people = skicover.people(found)
    shown = [p["name"] for m in at.main.markdown for p in people
             if f"<div class='rb-todo-title'>{html.escape(p['name'])}" in m.value]
    assert shown == [p["name"] for p in people]  # in the lists' own order, each once
    text = _plain(_texts(at, main=True))
    assert all(p["words"] in text for p in people)  # each with their week's lessons, never by seniority


def test_someone_teaching_at_another_resort_that_day_is_only_under_resort_change(w):
    ev = _callout(w)
    spec = ski_cover.spec_of(w.ctx, ev)
    found = skicover.cover_lists(spec, w.events, w.staff, w.ctx.plans, w.ski)
    lessons = ski_cover._lessons(w.ctx)
    that_day = lessons[lessons["day"] == spec["day"]]

    def resorts(p) -> set[str]:
        return set(that_day.loc[that_day["staff"].map(lambda s: p["staff_id"] in s), "resort"].fillna(""))
    for p in found.resort_change:
        assert resorts(p) - {spec["resort"]}, p["name"]
        assert p["staff_id"] not in {q["staff_id"] for q in [*found.same_resort, *found.call_list]}
        assert "resort change" in _plain(needs_view.person_html(p))  # said on their row too
    for p in found.same_resort:
        assert not resorts(p) - {spec["resort"]}, p["name"]
        assert "resort change" not in _plain(needs_view.person_html(p))


def test_no_one_not_checked_off_is_suggested_anywhere(w):
    ev = _callout(w)
    no = _not_checked_off(w, ev)
    assert no, "the sample has people not checked off for the call-out's lesson"

    def ids(people) -> set[str]:
        return {p["staff_id"] for p in people}
    # Details' best fit, Someone called out's list, Offer this shift's list and Needs attention's adds.
    best = fixes.best_add(ev, w.events, w.staff, w.ctx.snap.resources, w.ctx.plans, ski=w.ski)
    assert best is not None and best[2]["staff_id"] not in no
    free, left = fixes.cover(ev, w.events, w.staff, w.ctx.plans, mine=["Ski & Snowboard"], ski=w.ski)
    assert free and not ids(free) & no
    pool = offers.who_could_take(w.events, w.staff, ev, "instructor", w.ctx.plans, ski=w.ski)
    assert list(pool["staff_id"]) == [p["staff_id"] for p in free]
    adds = fixes.add_options(ev, w.events, w.staff, w.ctx.plans, ski=w.ski)
    assert adds and not {f.rows[0]["value"] for f in adds} & no
    # Without the ski sheet's inputs the same lists named someone not checked off: what ski= is for.
    assert ids(fixes.cover(ev, w.events, w.staff, w.ctx.plans)[0]) & no
    assert set(offers.who_could_take(w.events, w.staff, ev, "instructor", w.ctx.plans)["staff_id"]) & no


def test_left_out_says_who_isnt_checked_off_and_keeps_the_exact_staff_reasons(w):
    ev = _callout(w)
    no = _not_checked_off(w, ev)
    free, left = fixes.cover(ev, w.events, w.staff, w.ctx.plans, ski=w.ski)
    why = {p["staff_id"]: reason for p, reason in left}
    assert why[SKI_SEED["callout"]["instructor"]] == fixes.SAID_NO
    assert {s for s, r in why.items() if r == skicover.NOT_CHECKED_OFF} <= no
    assert all(r in (skicover.NOT_CHECKED_OFF, fixes.SAID_NO) for s, r in why.items() if s in no)
    assert [s for s in no if s in why]  # the ski team's own people not checked off are said so
    # Someone on another lesson then keeps the staff rules' exact words, not "booked elsewhere that day".
    assert any(r.startswith("already on ") for r in why.values())
    assert not {p["staff_id"] for p in free} & set(why)
    roles = dict(zip(w.staff["staff_id"], w.staff["role"]))
    assert "volunteer" not in {roles[s] for s in why}


def test_cover_keeps_the_ski_lists_order_whatever_my_programs(w, monkeypatch):
    """Someone called out lists a ski lesson's people in its lists' own order (Same resort, Resort change, Call
    list, each in the one order), as Details' best fit and Who could cover do: My programs move nobody up, so all
    three name the same person first (fixes.rank_people)."""
    ev = _callout(w)
    found = skicover.people(skicover.cover_lists(ski_cover.spec_of(w.ctx, ev), w.events, w.staff, w.ctx.plans,
                                                 w.ski))
    elsewhere = found[-1]["staff_id"]  # the last of the lists, said here to be in another program
    real = skicover.people
    monkeypatch.setattr(skicover, "people", lambda cover: [
        {**p, "department": "Recreation"} if p["staff_id"] == elsewhere else p for p in real(cover)])
    for mine in (["Recreation"], ["Ski & Snowboard"], []):
        free, _ = fixes.cover(ev, w.events, w.staff, w.ctx.plans, mine=mine, ski=w.ski)
        assert [p["staff_id"] for p in free] == [p["staff_id"] for p in found], mine
        assert [p["best"] for p in free] == [True] + [False] * (len(free) - 1)


def test_inside_each_list_at_work_comes_first_then_the_fewest_lessons(w):
    """The order inside Same resort, Resort change and Call list (skicover.rank_key) is the one order every list of
    who could do a booking uses: someone at work then (it adds no hours) before someone not working that day,
    whatever their lessons; then the fewest equipment lessons, then lessons; never seniority or check-offs."""
    off = {"status": needs.OFF_SHIFT, "usual": "", "equipment_lessons": 0, "lessons": 0, "hours_this_week": 0.0,
           "name": "Ash Example", "department": "Ski & Snowboard"}
    at_work = {**off, "status": needs.AT_WORK, "equipment_lessons": 2, "lessons": 6, "hours_this_week": 30.0,
               "name": "Zed Example"}
    assert sorted([off, at_work], key=skicover.rank_key) == [at_work, off]
    one_eq = {**off, "equipment_lessons": 1, "lessons": 1, "name": "Ash Example"}
    five = {**off, "lessons": 5, "name": "Bay Example"}
    assert sorted([one_eq, five], key=skicover.rank_key) == [five, one_eq]
    assert sorted([{**five, "lessons": 1}, one_eq], key=skicover.rank_key)[0] is not one_eq
    # The sample's call-out: each list in that order.
    found = skicover.cover_lists(ski_cover.spec_of(w.ctx, _callout(w)), w.events, w.staff, w.ctx.plans, w.ski)
    for name in skicover.LISTS:
        listed = getattr(found, name)
        assert listed == sorted(listed, key=skicover.rank_key), name


def test_conflicts_ways_to_fix_put_on_a_ski_lesson_only_people_checked_off(w):
    hits = _ski_hits(w)
    assert hits, "the sample has conflicts on ski sheet lessons"
    named_before = 0
    for hit, lessons in hits:
        found, _ = fixes.options(hit, w.events, w.staff, w.ctx.snap.resources, w.ctx.plans, today=TODAY, ski=w.ski)
        put_on = _put_on(found, lessons)
        assert not _unchecked(w, put_on, lessons), [f.label for f in found]
        assert all(skicover.checked_off(r["value"], skicover.spec_of(lessons[r["event_id"]], w.ski)["discipline"],
                                        w.ski) for f in found for r in f.rows if r["event_id"] in lessons
                   and r["kind"] == "staff")
        before, _ = fixes.options(hit, w.events, w.staff, w.ctx.snap.resources, w.ctx.plans, today=TODAY)
        named_before += bool(_unchecked(w, _put_on(before, lessons), lessons))
    assert named_before, "without ski= a swap named someone not checked off"


def test_the_conflicts_page_passes_the_ski_sheet_to_ways_to_fix_it(w, needs_page):  # noqa: F811
    # A hit still to come whose swaps, worked out without the ski sheet, named someone not checked off.
    hit, lessons = next((h, ls) for h, ls in _ski_hits(w) if h["date"] >= TODAY and _unchecked(
        w, _put_on(fixes.options(h, w.events, w.staff, w.ctx.snap.resources, w.ctx.plans, today=TODAY)[0], ls),
        ls))
    card = ui.wkey(hit["key"])
    at = needs_page(PM, {"programs": "ski"}, page="conflicts")
    assert errors(at) == []
    # Conflicts lists each hit as a row (Wave 16) and works out Ways to fix it for the one open.
    from .test_conflicts_list import context, find_row
    assert find_row(at, context(at, PM), lambda r: r["key"] == hit["key"]) == card
    at.button(key=f"cr-{card}").click().run()
    assert errors(at) == []
    # Each fix's name on its row (its buttons are the Assign form's: Assign and publish, Save as a draft).
    shown = [_plain(x) for m in at.markdown for x in re.findall(r"<div class='rb-way[^']*'><strong>(.*?)</strong>",
                                                                m.value)]
    found, _ = fixes.options(hit, w.events, w.staff, w.ctx.snap.resources, w.ctx.plans, today=TODAY, ski=w.ski)
    assert shown and shown == [f.label for f in found]
    assert len([b for b in at.button if str(b.key).startswith(f"fix-cp{card}-")]) == len(found)


def test_fixes_best_fit_for_a_ski_lesson_is_checked_off_and_has_every_free_column(w):
    ev = _callout(w)
    spec = ski_cover.spec_of(w.ctx, ev)
    fix, new, person = fixes.best_add(ev, w.events, w.staff, w.ctx.snap.resources, w.ctx.plans, ski=w.ski)
    assert set(needs.FREE_COLUMNS) <= set(person) and person["list"] in skicover.LISTS
    assert skicover.checked_off(person["staff_id"], spec["discipline"], w.ski) is True
    first = skicover.people(skicover.cover_lists(spec, w.events, w.staff, w.ctx.plans, w.ski))[0]
    assert person["staff_id"] == first["staff_id"]
    assert f"{fixes.first_name(person['name'])} has {person['words']}" in fix.changes  # the week's lessons, not hours


def test_ski_none_and_any_other_booking_are_as_before(w):
    others = [e for e in w.ctx.by_id.values() if e.get("department") == "Equestrian" and e.get("staff")
              and e.get("event_type") in ("individual lesson", "session", "day group")][:3]
    # A Salesforce ski offering, and a ski session the sheet lists outside its lesson grid.
    others.append(next(e for e in w.ctx.by_id.values() if e.get("event_type") == "offering"
                       and e.get("program_code") == "SKI"))
    others.append(next(e for e in w.ctx.by_id.values() if e.get("department") == "Ski & Snowboard"
                       and e.get("event_type") == "session" and not skicover.is_sheet_lesson(e, w.ski)))
    assert len(others) == 5
    for ev in others:
        assert not skicover.is_sheet_lesson(ev, w.ski)
        for name in ("free_people", "add_options"):
            got = getattr(fixes, name)(ev, w.events, w.staff, w.ctx.plans, ski=w.ski)
            assert got == getattr(fixes, name)(ev, w.events, w.staff, w.ctx.plans)
        with_ski = fixes.cover(ev, w.events, w.staff, w.ctx.plans, ski=w.ski)
        assert with_ski == fixes.cover(ev, w.events, w.staff, w.ctx.plans)
        a = offers.who_could_take(w.events, w.staff, ev, "staff", w.ctx.plans, ski=w.ski)
        assert a.equals(offers.who_could_take(w.events, w.staff, ev, "staff", w.ctx.plans))
        one = fixes.best_add(ev, w.events, w.staff, w.ctx.snap.resources, w.ctx.plans, ski=w.ski)
        two = fixes.best_add(ev, w.events, w.staff, w.ctx.snap.resources, w.ctx.plans)
        assert (one is None) == (two is None) and (one is None or (one[0], one[2]) == (two[0], two[2]))
    # A ski sheet lesson with ski=None is as before too: who_is_free's people, nothing from the ski lists.
    plain = fixes.free_people(_callout(w), w.events, w.staff, w.ctx.plans, n=20)
    assert plain and all("list" not in p for p in plain)


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def test_the_unmapped_discipline_says_cant_check_no_mapping(w, ski_app):
    ev = _unmapped(w)
    assert ski_cover.cant_words(w.ctx, ev) == "Can't check: no mapping."
    at = ski_app("panel", ev["event_id"])
    assert errors(at) == []
    raw = _texts(at, main=True)
    assert "Can't check: no mapping." in _plain(raw) and "rb-st-unknown" in raw
    assert "rb-todo-title" not in raw and not [b for b in at.button if b.label == "Assign"]  # nobody listed
    at = ski_app("details", ev["event_id"])
    assert errors(at) == []
    raw = _texts(at, main=True)
    rule = catalog.rule("ski_aud_08").name
    assert "rb-st-unknown" in raw and f"{rule}. Can't check: no mapping." in _plain(raw)
    assert SKI_UNMAPPED not in _plain(raw).casefold()  # never the discipline


def test_the_deer_valley_line_shows_30_hours_out_and_not_60_or_elsewhere(w, ski_app):
    key = _not_on_sheet_at_dv(w)
    spec = ski_cover.spec_of_booking(w.ctx, key)
    assert spec["start"] - pd.Timestamp(NOW) == pd.Timedelta(hours=30) and spec["resort"] == C.SKI_DV_CODE
    assert ski_cover.dv_words(w.ctx, spec) == skicover.DV_WORDS
    later = {**spec, "start": spec["start"] + pd.Timedelta(hours=30), "end": spec["end"] + pd.Timedelta(hours=30)}
    assert ski_cover.dv_words(w.ctx, later) == ""  # 60 hours out
    assert ski_cover.dv_words(w.ctx, {**spec, "resort": ""}) == ""  # the home mountain
    assert ski_cover.dv_words(w.ctx, {**spec, "resort": "CY"}) == ""
    at = ski_app("booking", booking=key)
    assert errors(at) == []
    assert f"{ski_cover.MARKS['check']} Check:</span> {skicover.DV_WORDS}" in _plain(_texts(at, main=True))


def test_the_same_half_facts_carry_no_combining_words(w, ski_app):
    lessons = ski_cover._lessons(w.ctx)
    ev = next(e for e in sorted(_sheet_lessons(w), key=lambda e: e["start"])
              if not skicover.same_half(ski_cover.spec_of(w.ctx, e), lessons).empty)
    facts = skicover.same_half(ski_cover.spec_of(w.ctx, ev), lessons)
    at = ski_app("panel", ev["event_id"])
    assert errors(at) == []
    [block] = [m.value for m in at.main.markdown if ski_cover.SAME_HALF in m.value]
    assert (ski_cover.SAME_HALF, ui.plural(len(facts), "lesson")) in _heads([SimpleNamespace(value=block)])
    words = _plain(re.sub(r"<[^>]+>", " ", block))
    assert not COMBINING.search(words), words
    assert all(_plain(f) in words for f in facts["words"])
    assert not [b for b in at.button if "combin" in str(b.label).lower()]


def test_person_rows_say_their_week_and_a_resort_change(w):
    found = skicover.people(skicover.cover_lists(ski_cover.spec_of(w.ctx, _callout(w)), w.events, w.staff,
                                                 w.ctx.plans, w.ski))
    for p in found:
        row = needs_view.person_html(p, w.ctx.levels)
        assert p["words"] in _plain(row)
        assert ("resort change" in _plain(row)) == (p["list"] == "resort_change")
        assert "resort change" not in row  # kept whole: never "resort" at a line's end and "change" under it
        meta = re.search(r"<div class='rb-todo-meta'>([^<]*lessons? this week[^<]*)</div>", row).group(1)
        assert not re.search(r"\d ", meta), meta  # each count stays with its noun: never "7" alone on a line
        brief = _plain(needs_view.person_html(p, brief=True))
        assert p["words"] not in brief and "resort change" not in brief  # never a colleague's week to staff
    plain = {k: v for k, v in found[0].items() if k != "list"}
    assert plain["words"] not in _plain(needs_view.person_html(plain))  # anyone else's row: as before


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def test_open_needs_who_could_cover_lists_the_ski_lists_and_writes_nothing(w, needs_page):  # noqa: F811
    ev = _callout(w)
    eid = ev["event_id"]
    at = needs_page(PM, state={"needs_cover": _need(ev)})
    assert errors(at) == []
    db = _db(at)
    version, logged = db.version(), len(db.rows("audit_log"))
    found = skicover.people(skicover.cover_lists(ski_cover.spec_of(w.ctx, ev), w.events, w.staff, w.ctx.plans,
                                                 w.ski))
    mine = {ui.wkey(f"cover-{eid}", "assign", p["staff_id"]): p["staff_id"] for p in found}
    picks = [b for b in at.button if b.key in mine]
    assert [mine[b.key] for b in picks] == [p["staff_id"] for p in found]  # every one of them, in order
    heads = _heads(at.markdown)
    assert [h for h in heads if h[0] in ski_cover.LIST_WORDS.values()] == [
        (ski_cover.LIST_WORDS[n], ui.plural(len([p for p in found if p["list"] == n]), "person", "people"))
        for n in skicover.LISTS]
    no = {ui.wkey(f"cover-{eid}", "assign", s) for s in _not_checked_off(w, ev)}
    assert not [b for b in at.button if b.key in no]
    # Offer this shift, under the lists, goes to the same people.
    asked = set(offers.asked(w.ctx.plans, eid, "instructor"))
    fresh = [p for p in found if p["staff_id"] not in asked]
    offer_go = [b.label for b in at.button if str(b.key).endswith("-go") and b.label.startswith("Offer it to")]
    assert offer_go == [f"Offer it to {ui.plural(len(fresh), 'person', 'people')}"]
    picks[-1].click().run()  # Assign beside the last name: the check opens under it, nothing is saved
    assert errors(at) == []
    last = found[-1]["staff_id"]
    assert at.session_state[fill.UNDER][f"cover-{eid}"] == last
    under = f"{fill.form_key(eid)}-u-{ui.wkey(f'cover-{eid}', last)}"
    assert [b for b in at.button if b.key in (f"{under}-publish", f"{under}-add")]  # the Assign form's buttons
    assert db.version() == version and len(db.rows("audit_log")) == logged


def test_cover_address_opens_the_lists_for_a_booking_that_isnt_on_the_sheet(w, needs_page):  # noqa: F811
    key = _not_on_sheet_at_dv(w)
    at = needs_page(PM, {"cover": key})
    assert errors(at) == []
    assert "cover" not in at.query_params  # once
    need = at.session_state["needs_cover"]
    assert need["booking_key"] == key and need["event_id"] == ""
    text = _plain(_texts(at))
    assert ski_cover.NOT_ON_SHEET in text and skicover.DV_WORDS in text
    assert f"In the pop-up: {ski_cover.booking_title(w.ctx, key)} · " in text
    heads = [h[0] for h in _heads(at.markdown)]
    # Only the lists with someone on them: a list with nobody isn't drawn (G22, Wave 22).
    cover = skicover.cover_lists(ski_cover.spec_of_booking(w.ctx, key), w.events, w.staff, w.ctx.plans, w.ski)
    want = [ski_cover.LIST_WORDS[n] for n in skicover.LISTS if getattr(cover, n)]
    assert want and [h for h in heads if h in ski_cover.LIST_WORDS.values()] == want
    # No button puts anyone on a booking the ski sheet doesn't have, or offers it: it's added on the sheet.
    assigns = {ui.wkey("cover", "assign", s) for s in w.staff["staff_id"]}
    assert not [b for b in at.button if b.key in assigns or str(b.key).startswith("offer-")]
    assert not [b for b in at.button if b.label in ("Assign and publish", "Save as a draft")]


def test_someone_called_out_lists_only_people_checked_off_for_the_ski_lesson(w, needs_page):  # noqa: F811
    ev = _callout(w)
    state = {callout.WHO: SKI_SEED["callout"]["instructor"], callout.FROM: TODAY, callout.TO: TODAY}
    at = needs_page(PM, state=state, page="callout")
    assert errors(at) == []
    form = f"callout-asg-{ui.wkey(ev['event_id'])}"
    found = skicover.people(skicover.cover_lists(ski_cover.spec_of(w.ctx, ev), w.events, w.staff, w.ctx.plans,
                                                 w.ski))
    keys = {ui.wkey(form, "assign", s): s for s in w.staff["staff_id"]}
    listed = [keys[b.key] for b in at.button if b.key in keys]
    assert listed and set(listed) == {p["staff_id"] for p in found}
    assert not set(listed) & _not_checked_off(w, ev)
    words = _plain(_texts(at))
    assert skicover.NOT_CHECKED_OFF in words  # why they aren't listed, under "Not free then"
    assert f"{ui.plural(len(found), 'person', 'people')} {callout.CHECKED_OFF} " in words  # what the list holds


def test_details_draws_the_problems_and_who_could_cover(w, ski_app):
    lessons = (_callout(w), _with_problem(w, "ski_aud_08", ready=True), _with_problem(w, "ski_aud_09"))
    for ev in lessons:
        at = ski_app("details", ev["event_id"])
        assert errors(at) == []
        raw = _texts(at, main=True)
        assert f"<h3 class='rb-h3'>{ski_cover.HEAD}</h3>" in raw
        for p in ski_cover.problems(w.ctx, ev):
            assert ski_cover._line(p) in raw
            if p.severity == "conflict" and not p.cant_check:
                assert (f"{ski_cover.MARKS['conflict']} Conflict:</span> {catalog.rule(p.rule).name}. "
                        f"{p.words}") in _plain(raw)
        discipline = skicover.spec_of(ev, w.ski)["discipline"].casefold()
        if discipline not in str(ev["title"]).casefold():  # a title may name it already ("Snowboard lesson")
            assert discipline not in _plain(re.sub(r"<[^>]+>", " ", raw)).casefold()
    assert [p.rule for p in ski_cover.problems(w.ctx, lessons[1]) if not p.cant_check] == ["ski_aud_08"]
    # The call-out, still to come, has its best fit first, with the Assign form's own buttons, and Assign beside
    # each name; nothing is saved until one is pressed.
    at = ski_app("details", lessons[0]["event_id"])
    raw = _texts(at, main=True)
    assert raw.index("How to fix:") < raw.index(f">{ski_cover.HEAD}<")
    week = re.search(r"is the best fit: [^<]*? has ([^<]*?this week)", raw).group(1)
    assert not re.search(r"\d ", week), week  # "1 equipment lesson · 7 lessons": a count never alone on a line
    fit = ui._fit_key("runner", w.ctx.event(lessons[0]["event_id"]))
    assert [b.label for b in at.button if str(b.key).startswith(fit)] == ["Assign and publish", "Save as a draft"]
    found = skicover.people(skicover.cover_lists(ski_cover.spec_of(w.ctx, lessons[0]), w.events, w.staff,
                                                 w.ctx.plans, w.ski))
    assert len([b for b in at.button if b.label == "Assign"]) == len(found)


def test_details_says_how_to_fix_a_lesson_with_no_best_fit_shown(w, ski_app):
    """A lesson that needs an instructor and is already over (no best fit, no Assign) still tells a planner how to
    fix it, as Details does for every booking that needs someone; one still to come leads with its best fit."""
    past = next(e for e in sorted(_sheet_lessons(w), key=lambda e: e["start"])
                if e["start"] < pd.Timestamp(TODAY) and w.ctx.status(e).rule_id == "need_instructor")
    at = ski_app("details", past["event_id"])
    assert errors(at) == []
    raw = _plain(_texts(at, main=True))
    fix = [f.strip() for f in re.findall(r"How to fix:</strong> ([^<]*)", raw)]
    assert fix == [ski_cover.how_to_fix(w.ctx, ski_cover.spec_of(w.ctx, past))], fix
    assert fix[0] in (ski_cover.FIX_PEOPLE, ski_cover.FIX_NOBODY, ski_cover.FIX_CANT)
    assert "is the best fit" not in raw and not [b for b in at.button if b.label == "Assign"]
    assert raw.index("How to fix:") < raw.index(f">{ski_cover.HEAD}<")
    at = ski_app("details", _callout(w)["event_id"])
    assert len(re.findall("How to fix:", _texts(at, main=True))) == 1  # the best fit's, said once


def test_details_assign_beside_a_name_opens_the_pop_up_on_them_and_publishing_says_so(w, ski_app):
    ev = _callout(w)
    at = ski_app("open_details", ev["event_id"])
    db = _db(at)
    version = db.version()
    first = [b for b in at.button if b.label == "Assign"][0]  # the best fit: on that day's grid, at its resort
    first.click().run()
    assert errors(at) == [] and db.version() == version  # the Assign pop-up opened on them, nothing saved
    asked = at.session_state["_rb_assign"]
    person = asked["pick"]
    assert asked["event_id"] == ev["event_id"] and person and person not in _not_checked_off(w, ev)
    [box] = at.get("dialog")  # in Details' place: one pop-up at a time
    assert box.proto.dialog.title == "Fill this booking"
    key = fill.form_key(ev["event_id"])
    [publish] = [b for b in box.button if b.key == f"{key}-publish"]
    publish.click().run()
    assert errors(at) == []
    rows = db.rows("assignments")
    assert rows.iloc[-1]["value"] == person and rows.iloc[-1]["status"] == store.PUBLISHED
    said = _plain(_texts(at))
    assert "✓ Done:" in said and said.count(fill.SKI_TAIL) == 1  # the sheet is where instructors look


def test_details_best_fit_publish_says_to_write_it_on_the_ski_sheet_too(w, ski_app):
    """Details' best fit on a ski sheet lesson: once its Assign and publish saved, one quiet line says to write it on
    the ski sheet too (Roundup never writes to the sheet)."""
    ev = _callout(w)
    at = ski_app("details", ev["event_id"])
    assert errors(at) == [] and ski_cover.SHEET_TAIL not in _plain(_texts(at))
    fit = ui._fit_key("runner", w.ctx.event(ev["event_id"]))
    [go] = [b for b in at.button if str(b.key).startswith(fit) and b.label == "Assign and publish"]
    go.click().run()
    assert errors(at) == []
    assert _plain(_texts(at)).count(ski_cover.SHEET_TAIL) == 1


def test_a_call_list_pick_says_they_arent_on_the_grid_and_saves_as_a_draft(w, ski_app):
    """Someone on the Call list isn't on that day's grid: the Assign pop-up's check says so as the must-rule it
    breaks (AUD-09, which planning.preview doesn't run), with what to do, and a broken must-rule is a conflict like
    any other, so the pick saves as a draft only until the ski sheet puts them on the grid."""
    ev = _callout(w)
    found = skicover.cover_lists(ski_cover.spec_of(w.ctx, ev), w.events, w.staff, w.ctx.plans, w.ski)
    assert found.call_list
    at = ski_app("open_details", ev["event_id"])
    db = _db(at)
    version = db.version()
    [b for b in at.button if b.label == "Assign"][-1].click().run()  # the last of the Call list
    assert errors(at) == [] and db.version() == version
    person = at.session_state["_rb_assign"]["pick"]
    assert person == found.call_list[-1]["staff_id"]
    [box] = at.get("dialog")
    text = _plain(" ".join(m.value for m in box.markdown))
    name = w.ctx.staff_name(person)
    assert f"{people.short_name(name)} isn't on that day's grid." in text
    assert f"{skicover.CALL_FIRST}." in text  # the words beside their name on the Call list (Wave 22)
    key = fill.form_key(ev["event_id"])
    assert not [b for b in box.button if b.key == f"{key}-publish"]
    assert [b for b in box.button if b.key == f"{key}-add"]  # a draft only


def test_details_opened_on_a_ski_lesson_shows_its_problems_and_who_could_cover(w, ski_app):
    names = dict(zip(w.staff["staff_id"], w.staff["name"]))
    for ev in (_callout(w), _with_problem(w, "ski_aud_08", ready=True), _with_problem(w, "ski_aud_09")):
        at = ski_app("open_details", ev["event_id"])
        assert errors(at) == []
        raw = _texts(at)
        assert f"<h3 class='rb-h3'>{ski_cover.HEAD}</h3>" in raw
        assert all(ski_cover._line(p) in raw for p in ski_cover.problems(w.ctx, ev))
        # The ski lists, never the general Free then table (which would list people not checked off).
        assert f"aria-label=\"{html.escape('Free for ' + str(ev['title']))}\"" not in raw
        assert not any(f"<div class='rb-todo-title'>{html.escape(names[s])}" in raw for s in _not_checked_off(w, ev))


def test_details_says_conflict_in_the_status_of_a_ready_lesson_a_must_rule_holds_against(w, ski_app):
    """A Ready lesson whose instructor isn't checked off (AUD-08) says "⚠︎ Conflict" beside "✓ Ready", as the line
    under it does, and never "nothing is missing" (Conflicts doesn't count the ski must-rules yet)."""
    ev = _with_problem(w, "ski_aud_08", ready=True)
    assert w.ctx.status(ev).key == "ready" and ev["event_id"] not in w.ctx.conflict_ids
    at = ski_app("open_details", ev["event_id"])
    assert errors(at) == []
    raw = _texts(at)
    head = re.search(r"<div class='rb-fixbox-head'>(.*?)</div>", raw)
    assert head and "rb-st-conflict" in head.group(1) and "rb-st-ready" not in head.group(1)  # never Ready beside it
    assert "nothing is missing" not in raw
    assert all(ski_cover._line(p) in raw for p in ski_cover.problems(w.ctx, ev))


def test_details_best_fit_on_a_ski_lesson_is_checked_off(w, ski_app):
    ev = _callout(w)
    at = ski_app("open_details", ev["event_id"])
    assert errors(at) == []
    m = re.search(r"How to fix:</strong> (.+?) is the best fit", _plain(_texts(at)))
    assert m
    ids = dict(zip(w.staff["name"], w.staff["staff_id"]))
    assert ids[m.group(1)] not in _not_checked_off(w, ev)


def test_the_assign_form_still_lists_everyone_for_a_managers_own_pick(w):
    """The Assign form's Person picker keeps everyone: a manager's own pick, which AUD-08 then checks."""
    ev = w.ctx.event(_callout(w)["event_id"])
    ids, _ = assign._staff_options(w.ctx, ev, True)
    assert _not_checked_off(w, ev) & set(ids)
