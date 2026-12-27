"""Time off reaches every page (roundup/away.py): each lesson is marked with who on it is on time off as the
schedule loads, so a lesson whose instructors are all away reads "No instructor", on time off, on Home, the
Calendar, Open needs, the TV board and To do. The person stays on the lesson, so the time-off conflict still
shows, and nothing ever says why they are off.

Invented data only: hand-made bookings, and the invented sample (on its own dates, and moved to follow a
pinned today) with its seed store. Sample people are never named here: the sample is searched for them."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest

from roundup import away, data, needs, people, planning, readiness, rules, sampleshift, store, todo, tv, ui
from roundup import config as C
from roundup.store import Store
from roundup.theme import CANCELLED, NEEDS, NO_INSTRUCTOR, READY
from roundup.views import home

from .conftest import WED, ev, events, person, resources_df, staff_df
from .test_todo import NOW, PM, context

ONE = "The instructor on it is on time off."
# Words a reason for time off might use: never on screen, in the mark or in a need.
REASONS = {"sick", "vacation", "medical", "personal", "doctor", "illness", "family", "surgery", "pto"}


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)   # never the real time of day


def team() -> pd.DataFrame:
    return staff_df(person("pat", name="Pat Example"), person("sam", name="Sam Example"),
                    person("lee", name="Lee Example"), person("vic", role="volunteer", name="Vic Example"))


def lesson(title="AR - Morning Group", start="09:00", end="10:15", **kw) -> dict:
    return ev(title, start=f"{WED} {start}", end=f"{WED} {end}", **kw)


def time_off(start: str, end: str, *who: str, title="Pat · Time off", **kw) -> dict:
    """A time-off entry, as Outlook or the ski sheet has one (its title never says why)."""
    return ev(title, start=start, end=end, event_type="time off", staff=list(who), code="", **kw)


def approved(staff_id: str, day: str = WED, start=None, end=None, status="approved", n: int = 1) -> dict:
    """Time off asked for or approved in Roundup (whole day without times)."""
    return {"id": n, "staff_id": staff_id, "day": day, "start_time": start, "end_time": end, "kind": "off",
            "status": status}


def plans(*rows: dict, assignments: list[dict] | None = None) -> planning.Plans:
    return planning.Plans(availability_exceptions=pd.DataFrame(list(rows)),
                          assignments=pd.DataFrame(assignments or []))


def by_id(frame: pd.DataFrame) -> dict[str, dict]:
    return {r["event_id"]: r for r in frame.to_dict("records")}


def status(row: dict) -> readiness.Status:
    return readiness.status_of(row, {"vic"})


# ---------------------------------------------------------------------------
# The mark: who on each lesson is away
# ---------------------------------------------------------------------------
def test_a_lesson_whose_instructor_is_on_time_off_in_outlook_has_no_instructor():
    df = events(lesson(staff=["pat"], event_id="a"),
                time_off(f"{WED} 00:00", "2026-12-10 00:00", "pat", all_day=True, event_id="t"))
    rows = by_id(away.mark(df, team()))
    a = rows["a"]
    assert (a["away"], a["away_left"], a["away_need"]) == (["pat"], 0, 1)
    assert a["staff"] == ["pat"]  # still on it: the time-off conflict shows too
    st = status(a)
    assert (st.key, st.label, st.detail, st.rule_id) == (NO_INSTRUCTOR, "No instructor", ONE, "need_instructor")
    assert needs.needs_of(a) == [("instructor", 1, ONE)]
    assert rows["t"]["away"] == []  # the time off itself isn't a lesson
    conflicts = rules.run_all_checks(away.mark(df, team()), team(), resources_df())
    assert any(r == "staff_double_booked" and set(ids) == {"a", "t"}
               for r, ids in zip(conflicts["rule_id"], conflicts["event_ids"]))


def test_the_snapshot_is_marked_as_it_loads(sample_snapshot):
    assert set(away.COLUMNS) <= set(sample_snapshot.events.columns)


def test_a_part_day_counts_only_where_it_overlaps():
    """The ski sheet's half day off ("Pat OFF" for the afternoon) takes Pat off the afternoon lesson only."""
    sheet = dict(source="ski_schedule", event_type="individual lesson", code="SKI", department="Ski & Snowboard")
    df = events(lesson("Ski lesson · A.B.", "09:00", "11:00", staff=["pat"], event_id="am", **sheet),
                lesson("Ski lesson · C.D.", "13:00", "15:00", staff=["pat"], event_id="pm", **sheet),
                time_off(f"{WED} 12:00", f"{WED} 16:30", "pat", title="Pat OFF", source="ski_schedule",
                         event_id="t"),
                time_off(f"{WED} 08:00", f"{WED} 12:00", "pat", title="Pat OFF", source="ski_schedule",
                         status="cancelled", event_id="gone"))
    rows = by_id(away.mark(df, team()))
    assert rows["am"]["away"] == [] and rows["pm"]["away"] == ["pat"]  # a cancelled time off never counts
    assert status(rows["am"]).key == READY and status(rows["pm"]).key == NO_INSTRUCTOR


def test_time_off_approved_in_roundup_marks_the_lessons_it_overlaps():
    df = events(lesson("AR - Morning Group", "09:00", "10:15", staff=["pat"], event_id="am"),
                lesson("AR - Afternoon Group", "13:00", "14:15", staff=["pat"], event_id="pm"),
                lesson("AR - Sam's Group", "13:00", "14:15", staff=["sam"], event_id="sam"))
    rows = by_id(planning.merge(df, plans(approved("pat", start="12:00", end="17:00"),
                                          approved("sam", status="proposed", n=2)), team()))
    assert rows["am"]["away"] == [] and rows["pm"]["away"] == ["pat"]
    assert rows["sam"]["away"] == []  # only asked for: Sam is still teaching
    rows = by_id(planning.merge(df, plans(approved("pat")), team()))  # the whole day
    assert rows["am"]["away"] == rows["pm"]["away"] == ["pat"]
    # The snapshot's own mark comes from the sources alone; merged with no plans, nothing changes.
    assert by_id(planning.merge(df, planning.Plans(), team()))["pm"]["away"] == []


def test_time_off_for_part_of_a_day_overlaps_or_it_doesnt():
    p = plans(approved("pat", start="12:00", end="17:00"))
    day = date.fromisoformat(WED)
    at = lambda hm: pd.Timestamp(f"{WED} {hm}")  # noqa: E731
    assert planning.time_off(p, "pat", day)  # any time off that day, as the rules ask
    assert not planning.time_off(p, "pat", day, at("09:00"), at("10:00"))
    assert not planning.time_off(p, "pat", day, at("17:00"), at("18:00"))  # it ends as the booking starts
    assert planning.time_off(p, "pat", day, at("11:30"), at("12:30"))
    assert planning.time_off(plans(approved("pat")), "pat", day, at("09:00"), at("10:00"))  # a whole day
    # A booking over several days is off if it overlaps on any of them.
    assert planning.off_during(p, "pat", pd.Timestamp("2026-12-08 09:00"), at("13:00"))
    assert not planning.off_during(p, "pat", pd.Timestamp("2026-12-08 09:00"), at("11:00"))
    assert not planning.off_during(p, "sam", at("13:00"), at("14:00"))


def test_volunteers_are_never_away_and_never_count_as_instructors():
    """A ski lesson lists its volunteer too: with its instructor away nobody teaches it (it needs an instructor,
    not "1 more staff"), and a volunteer away takes nobody off it."""
    sheet = dict(source="ski_schedule", event_type="individual lesson", code="SKI", department="Ski & Snowboard")
    df = events(lesson("Ski lesson · A.B.", staff=["pat", "vic"], event_id="a", **sheet),
                time_off(f"{WED} 08:00", f"{WED} 12:00", "pat", event_id="t"))
    a = by_id(away.mark(df, team()))["a"]
    assert (a["away"], a["away_left"]) == (["pat"], 0)
    assert needs.needs_of(a) == [("instructor", 1, ONE)] and status(a).key == NO_INSTRUCTOR
    df = events(lesson("Ski lesson · A.B.", staff=["pat", "vic"], event_id="a", **sheet),
                time_off(f"{WED} 08:00", f"{WED} 12:00", "vic", event_id="t"))
    a = by_id(away.mark(df, team()))["a"]
    assert a["away"] == [] and needs.needs_of(a) == [] and status(a).key == READY


def test_someone_added_in_roundup_to_cover_makes_it_whole_and_the_conflict_stays():
    df = events(lesson(staff=["pat"], event_id="a"))
    add = [{"id": 1, "event_id": "a", "kind": "staff", "value": "sam", "status": "published", "replaces": ""}]
    p = plans(approved("pat"), assignments=add)
    merged = planning.merge(df, p, team())
    a = by_id(merged)["a"]
    assert a["staff"] == ["pat", "sam"] and a["away"] == ["pat"]  # Pat stays on it
    assert status(a).key == READY and needs.needs_of(a) == []
    found = rules.run_all_checks(merged, team(), resources_df(), plans=p)
    assert [tuple(ids) for r, ids in zip(found["rule_id"], found["event_ids"]) if r == "on_time_off"] == [("a",)]
    # Two booked and one away: a person short until a third is added (a swap for the one away works too).
    pair = events(lesson(staff=["pat", "lee"], event_id="b"))
    b = by_id(planning.merge(pair, plans(approved("pat")), team()))["b"]
    st = status(b)
    assert (st.key, st.label, st.detail) == (NEEDS, "Needs 1 more staff", "1 of the 2 instructors on it is on time off.")
    assert needs.needs_of(b) == [("staff", 1, "1 of the 2 instructors on it is on time off.")]
    for change in ({"value": "sam", "replaces": ""}, {"value": "sam", "replaces": "pat"}):
        row = {"id": 1, "event_id": "b", "kind": "staff", "status": "published", **change}
        b = by_id(planning.merge(pair, plans(approved("pat"), assignments=[row]), team()))["b"]
        assert status(b).key == READY and needs.needs_of(b) == [], change


def test_a_draft_cover_is_seen_by_planners_only():
    """A draft cover is seen by those who see drafts (planners), and the lesson still has no instructor until it is
    published (docs/DECISIONS.md 43: rule need_publish, "publish it on Assignments"); asked without drafts, the
    draft is what covers it. Everyone else still sees it uncovered, on time off."""
    df = events(lesson(staff=["pat"], event_id="a"))
    draft = [{"id": 1, "event_id": "a", "kind": "staff", "value": "sam", "status": "draft", "replaces": ""}]
    p = plans(approved("pat"), assignments=draft)
    planners = by_id(planning.merge(df, p, team()))["a"]
    st = status(planners)
    assert (st.key, st.rule_id, st.detail) == (NO_INSTRUCTOR, readiness.DRAFT_RULE, readiness.DRAFT_ONLY)
    assert readiness.status_of(planners, {"vic"}, drafts=False).key == READY
    others = status(by_id(planning.merge(df, p.published_only(), team()))["a"])
    assert (others.key, others.rule_id, others.detail) == (NO_INSTRUCTOR, "need_instructor", ONE)


def test_a_preview_keeps_the_time_off_already_approved(monkeypatch):
    """What an assignment would break is worked out on the week merged again with it in: its lessons keep the
    time off already approved, so the rules' saved parts still fit them (roundup/rulecache.py)."""
    df = events(lesson(staff=["pat"], event_id="a"), lesson("AR - Other Group", "11:00", "12:00", event_id="b"))
    p = plans(approved("pat"))
    merged = planning.merge(df, p, team())
    seen, real = [], rules.run_all_checks
    monkeypatch.setattr(rules, "run_all_checks", lambda evs, *a, **k: (seen.append(evs), real(evs, *a, **k))[1])
    planning.preview(merged, team(), resources_df(), p, assignment={"event_id": "b", "kind": "staff", "value": "sam"})
    assert len(seen) == 2 and all(by_id(f)["a"]["away"] == ["pat"] for f in seen)


def test_only_lessons_that_happen_count_anyone_away():
    df = events(lesson("Staff meeting", event_type="meeting", staff=["pat"], code="", event_id="meet"),
                lesson(staff=["pat"], status="cancelled", event_id="gone"),
                lesson("Front desk", event_type="staff shift", staff=["pat"], code="", event_id="shift"))
    rows = by_id(planning.merge(df, plans(approved("pat")), team()))
    assert all(r["away"] == [] for r in rows.values())
    assert not status(rows["meet"]).applies and status(rows["gone"]).key == CANCELLED
    assert all(needs.needs_of(r) == [] for r in rows.values())


def test_never_a_reason_and_never_who():
    """The mark holds ids only, the words say "on time off", and a card counts who is away instead of naming
    them (people on time off aren't listed as teaching it)."""
    df = events(lesson(staff=["pat", "lee"], event_id="b"),
                time_off(f"{WED} 00:00", "2026-12-10 00:00", "pat", all_day=True, notes="Vacation", event_id="t"))
    b = by_id(away.mark(df, team()))["b"]
    st = status(b)
    roster = people.Roster.from_staff(team())
    bits = readiness.card_bits(b, people.who(b, roster), st, roster=roster)
    assert bits == ["AR - Morning Group", "! Needs 1 more staff", "Lee E.", "1 instructor on time off", "The Ranch"]
    words = " ".join([*bits, st.detail, *(d for _, _, d in needs.needs_of(b))]).lower()
    assert "pat" not in words and not set(words.replace(".", " ").split()) & REASONS
    alone = by_id(away.mark(events(lesson(staff=["pat"], event_id="a"), time_off(f"{WED} 00:00", "2026-12-10 00:00",
                                                                                  "pat", all_day=True)), team()))["a"]
    bits = readiness.card_bits(alone, people.who(alone, roster), status(alone), roster=roster)
    assert bits[1:3] == ["✕ NO INSTRUCTOR", "1 instructor on time off"] and "Pat E." not in bits


# ---------------------------------------------------------------------------
# The planted lesson, the same on all five pages
# ---------------------------------------------------------------------------
def _all_away(merged: pd.DataFrame, volunteer_ids) -> list[dict]:
    """The lessons nobody can teach because everyone on them is on time off, but for the ski sheet's: the sample's
    lesson coverage sheet approves an instructor's time off with no sub while the sheet still has them on a lesson
    (AUD-09, a Thursday afternoon in each template week), and that lesson reads the same way. The seed's own is
    the other one."""
    return [r for r in merged.to_dict("records")
            if away.who(r) and readiness.status_of(r, volunteer_ids).detail.endswith("on time off.")
            and readiness.status_of(r, volunteer_ids).key == NO_INSTRUCTOR and r["source"] != "ski_schedule"]


def test_the_ski_sheets_approved_time_off_reads_the_same(sample_snapshot):
    """An approved lesson coverage request with no sub is time off (data._coverage_time_off), so the ski lesson its
    instructor is still on reads "No instructor": the instructor on it is on time off."""
    s = sample_snapshot
    vols = set(s.staff.loc[s.staff["role"] == "volunteer", "staff_id"])
    ski = [r for r in s.events.to_dict("records")  # marked as the snapshot loads
           if r["source"] == "ski_schedule" and away.who(r) and readiness.status_of(r, vols).key == NO_INSTRUCTOR]
    assert [(r["start"].strftime("%a"), r["start"].hour >= 12) for r in ski] == [("Thu", True), ("Thu", True)]
    assert all(readiness.status_of(r, vols).detail == ONE for r in ski)


def test_the_planted_lesson_reads_the_same_on_all_five_pages(sample_snapshot):
    s = sample_snapshot
    db = Store.open("sample", seed=C.SAMPLE_DIR / store.SEED_FILE)  # the committed seed, named outright
    ctx = context(db, PM, programs=["Recreation"], evs=s.events, staff=s.staff)
    merged = ctx.snap.events
    [lesson_] = _all_away(merged, ctx.volunteer_ids)  # the seed plants one
    eid, day = lesson_["event_id"], lesson_["start"].date()
    assert day == NOW.date() and lesson_["department"] == "Recreation"  # the planted Wednesday: To do's today
    # Calendar and Home's cards: the status, and a card that counts who is away instead of naming them.
    st = ctx.status(lesson_)
    assert (st.key, st.label, st.detail) == (NO_INSTRUCTOR, "No instructor", ONE)
    text = ui.card_text(lesson_, ctx)
    assert "✕ NO INSTRUCTOR" in text and "1 instructor on time off" in text
    assert people.short_name(ctx.staff_name(lesson_["away"][0])) not in text
    # Home: the red tile counts it.
    live = rules.active(ctx.fold_ski(ui.on_day(ctx.events, day)))
    tiles = home.day_tiles(ctx, live, pd.DataFrame(columns=rules.VIOLATION_COLUMNS),
                           needs.open_needs(live, day, day), day)
    assert eid in next(t for t in tiles if t["icon"] == "needs")["ids"]
    # Open needs: it needs an instructor, on time off.
    found = needs.open_needs(merged, day, day)
    assert found.loc[found["event_id"] == eid, ["kind", "detail"]].values.tolist() == [["instructor", ONE]]
    # The TV board: in the red "no instructor" band.
    assert eid in {r.event_id for r in tv.build_day(merged, s.staff, day, NOW).needs}
    # To do: find an instructor for it.
    assert any(eid in t.event_ids and t.key.startswith("noinst-") for t in todo.items(ctx, now=NOW))
    # The person stays on it, so the time-off conflict shows as well.
    assert lesson_["away"][0] in lesson_["staff"]
    hits = rules.run_all_checks(merged, s.staff, planning.resources_with(s.resources, merged, ctx.plans), s.window,
                                plans=ctx.plans)
    assert any(r == "on_time_off" and eid in ids for r, ids in zip(hits["rule_id"], hits["event_ids"]))


# ---------------------------------------------------------------------------
# The sample moved to follow today plants the same lesson in its own week
# ---------------------------------------------------------------------------
FAR = date(2027, 1, 20)  # a Wednesday six weeks after the anchor


@pytest.fixture(scope="module")
def moved(tmp_path_factory):
    root = tmp_path_factory.mktemp("copies")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
        mp.setattr(data, "mountain_now", lambda: datetime.combine(FAR, time(9)))
        mp.setattr(data, "mountain_today", lambda: FAR)
        where = sampleshift.folder(FAR, root=root)
        seed = sampleshift.seed_file(FAR, root=root)
        yield data.load_snapshot("sample", folder=where), seed


def test_the_moved_sample_plants_the_same_lesson_in_its_own_week(moved, sample_snapshot):
    snap, seed = moved
    merged = planning.merge(snap.events, planning.Plans.from_store(Store.open("sample", seed=seed)), snap.staff)
    vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"])
    [there] = _all_away(merged, vols)
    week = C.SAMPLE_ANCHOR_DATE + timedelta(days=7 * (sampleshift.weeks_ahead(FAR) + 1))  # the planted week
    assert there["start"].date() == week + timedelta(days=2)
    # The committed seed, named outright: while the fixture holds today far ahead, the default is the moved one.
    db = Store.open("sample", seed=C.SAMPLE_DIR / store.SEED_FILE)
    committed = planning.merge(sample_snapshot.events, planning.Plans.from_store(db), sample_snapshot.staff)
    [here] = _all_away(committed, vols)
    assert (there["title"], there["start"].time(), there["staff"]) == (here["title"], here["start"].time(), here["staff"])
    assert readiness.status_of(there, vols).detail == ONE
