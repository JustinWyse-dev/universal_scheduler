"""The sample looks like a busy, mostly-ready winter week for every role (roundup/sample_data.py's fill rows and the
rows after them), and none of what fills it raises a rule: every planted problem stays the one the tests expect.
Committed dates (conftest turns follow-today off); invented data only."""
from __future__ import annotations

import json
from collections import Counter
from datetime import timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, groupsplan, planning, readiness, rules, sample_data
from roundup.store import SEED_FILE, Store

A = C.SAMPLE_ANCHOR_DATE  # Mon Dec 7, 2026: the first template week; the second starts Mon Dec 14
DAYS = [A + timedelta(days=i) for i in range(14)]


@pytest.fixture(scope="module")
def gen():
    g = sample_data.Generator(A, C.SAMPLE_SEED)
    g.build()
    g.portal()
    g.lodge()
    return g


@pytest.fixture(scope="module")
def snap():
    return data.load_snapshot("sample")


@pytest.fixture(scope="module")
def added(gen, snap):
    """The events the fill and the rows after it made, found by their source: Outlook ids, lodge stays, offerings."""
    ids = set(gen.fill_ids) | set(gen.more_ids) | set(gen.more_stays) | set(gen.more_offerings)
    ev = snap.events[snap.events["source_id"].isin(ids)]
    assert set(ev["source_id"]) == ids  # every one of them is in the committed sample
    return ev


def _plans_of(snap):
    plans = planning.Plans.from_store(Store.open("sample", seed=C.SAMPLE_DIR / SEED_FILE))
    merged = planning.merge(snap.events, plans, snap.staff)
    return plans, merged


def test_nothing_the_fill_adds_raises_a_rule_with_or_without_the_seeds_plans(snap, added, gen):
    assert len(gen.fill_ids) >= 20 and gen.more_ids and len(gen.more_stays) == len(sample_data.MORE_STAYS)
    mine = set(added["event_id"])
    plain = rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window)
    plans, merged = _plans_of(snap)
    with_plans = rules.run_all_checks(merged, snap.staff, planning.resources_with(snap.resources, merged, plans),
                                      snap.window, plans=plans)
    for found in (plain, with_plans):
        named = [r["message"] for r in found.to_dict("records") if set(r["event_ids"]) & mine]
        assert named == []


def test_every_earlier_row_keeps_its_id_and_its_numbers(gen, monkeypatch):
    """The rows come after every earlier one and draw no random numbers: a sample made without them has every other
    Outlook row, offering and lodge stay exactly as it is."""
    for name in ("_week_b_group", "_competition_training", "_teen_night", "_more_trips", "_fill_template_weeks"):
        monkeypatch.setattr(sample_data.Generator, name, lambda self: None)
    before = sample_data.Generator(A, C.SAMPLE_SEED)
    before.build()
    now = {r["event_id"]: r for r in gen.rows if r["event_id"] not in set(gen.fill_ids) | set(gen.more_ids)}
    assert now == {r["event_id"]: r for r in before.rows}
    # The offerings and stays are written after every other: those before them are the same with or without the fill.
    new_offers, old_offers = gen.portal(), before.portal()
    assert set(gen.more_offerings) == set(before.more_offerings)
    assert new_offers[~new_offers["id"].isin(gen.more_offerings)].equals(
        old_offers[~old_offers["id"].isin(gen.more_offerings)])
    assert list(new_offers["id"][-len(gen.more_offerings):]) == gen.more_offerings
    stays = gen.lodge()
    assert list(stays["name"][-len(sample_data.MORE_STAYS):]) == gen.more_stays


def test_recreation_and_adventure_run_every_day_but_sunday(snap):
    ev = rules.active(snap.events)
    progs = ev[(ev["source"] == "outlook") & ~ev["all_day"] & ev["department"].isin(["Recreation", "Adventure"])
               & ev["event_type"].isin(C.PROGRAM_EVENT_TYPES)].drop_duplicates("event_id")
    per_day = Counter(progs["start"].dt.date)
    for day in DAYS:
        if day.weekday() < 6:
            assert per_day[day] >= (5 if day.weekday() == 5 else 6), day
    adventure = progs[progs["department"] == "Adventure"]
    assert {A + timedelta(days=1), A + timedelta(days=8)} <= set(adventure["start"].dt.date)  # both Tuesdays


def _ready_share(events, vols) -> float:
    keys = [readiness.status_of(r, vols).key for r in events.to_dict("records")]
    return keys.count(readiness.READY) / len(keys)


def test_most_recreation_and_equestrian_bookings_read_ready(snap):
    ev = rules.active(snap.events)
    ev = ev[ev["start"].dt.date.isin(DAYS) & ~ev["all_day"]]
    vols = frozenset(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"])
    rec = ev[ev["department"] == "Recreation"]
    eq = ev[(ev["department"] == "Equestrian") & ev["event_type"].isin(C.PROGRAM_EVENT_TYPES)]
    assert len(rec) >= 100 and _ready_share(rec, vols) >= 0.6
    assert len(eq) >= 40 and _ready_share(eq, vols) >= 0.6


def test_the_equestrian_lessons_short_of_volunteers_are_the_planted_ones():
    sheet = pd.read_csv(C.SAMPLE_DIR / C.EQUESTRIAN_SCHEDULE_FILE, dtype=str).fillna("")
    sheet = sheet[sheet["volunteer_roles"] != ""]
    short = sheet[sheet["volunteers_filled"].astype(int) < sheet["volunteer_roles"].str.split("; ").str.len()]
    days = lambda kind: Counter((pd.Timestamp(d).date() - A).days for d in short.loc[short["kind"] == kind, "date"])
    assert days("private") == {1: 1, 3: 1, 5: 1, 9: 1, 11: 1}
    assert {pd.Timestamp(d).weekday() for d in short.loc[short["kind"] == "group lesson", "date"]} == {2, 4}
    assert set(short["kind"]) == {"private", "group lesson", "eal", "group"}
    assert not (short["date"] == str(A + timedelta(days=10))).any()  # Thursday Dec 17: every lesson has its people


def test_the_second_week_has_an_overnight_group_with_its_lodge_rooms_matching_the_plan(snap):
    name = sample_data.WEEK_B_GROUP
    ev = rules.active(snap.events)
    stay = ev[(ev["event_type"] == "overnight group") & (ev["group_name"] == name) & ev["all_day"]]
    assert len(stay) == 1 and stay.iloc[0]["start"].date() == A + timedelta(days=10)
    shifts = ev[(ev["event_type"] == "GF shift") & (ev["group_name"] == name)]
    assert len(shifts) == 6
    nights = groupsplan.by_night(snap.big_picture, snap.events, A + timedelta(days=7), A + timedelta(days=13))
    mine = nights[nights["planned_groups"].apply(lambda g: name in g)]
    assert len(mine) >= 3
    assert set(mine["status"]) == {groupsplan.MATCHES} and set(mine["planned_rooms"]) == {6}
    assert set(mine["reserved_rooms"]) == {6}
    booked = groupsplan.by_group(snap.big_picture, snap.events).set_index("group")
    assert booked.loc[name, "status"] == groupsplan.BOOKED


def test_lodge_rooms_are_taken_most_nights_and_the_full_house_still_turns_26(snap):
    stays = groupsplan.lodge_stays(snap.events, program_only=False)
    nights = []
    for day in DAYS:
        night = pd.Timestamp(day) + pd.Timedelta(hours=20)
        nights.append(len({r for rs in stays[(stays["start"] <= night) & (stays["end"] > night)]["rooms"] for r in rs}))
    assert sum(n >= 2 for n in nights) >= 10 and max(nights) == 27
    assert sum(n >= 3 for n in nights[7:]) >= 5  # the second week too
    found = rules.check_lodge_turnover(snap.events)
    assert [(v.date, v.message[:30]) for v in found] == [(A + timedelta(days=5), "26 lodge rooms check out on Sa")]


def test_competition_and_community_have_people_and_bookings(snap):
    ev = rules.active(snap.events)
    ev = ev[ev["start"].dt.date.isin(DAYS)]
    comp = ev[ev["department"] == "Competition"]
    staffed = {s for people in comp["staff"] for s in people}
    coaches = set(snap.staff.loc[snap.staff["department"] == "Competition", "staff_id"])
    assert len(staffed & coaches) >= 2
    assert (ev["cal"] == "community").sum() >= 4
    teen = ev[ev["title"] == "PC ALL - Friday Teen Night"]
    assert len(teen) == 2 and set(teen["event_type"]) == {"camp"}


def test_the_ski_roster_has_fourteen_volunteers_and_none_is_on_the_staff_overrides(snap):
    vols = snap.staff[snap.staff["role"] == "volunteer"]
    assert len(vols) == 14
    assert set(sample_data.MORE_VOLUNTEERS) <= set(vols["name"])
    overrides = pd.read_csv(C.SAMPLE_DIR / "staff_overrides.csv", dtype=str)
    assert not set(vols["name"]) & set(overrides["name"])
    assert list(overrides["name"])[-2:] == [p.name for p in sample_data.Generator(A, C.SAMPLE_SEED).coaches]


def test_the_seeds_van_draft_and_time_off_stay_where_they_were():
    """The new trips end by 9:00 AM, before the morning groups, and the fill leaves the second Wednesday's 9:00 group
    and its lone teachers alone, so the seed's van draft is still V12 on that group and its time off is unmoved."""
    seed = json.loads((C.SAMPLE_DIR / SEED_FILE).read_text(encoding="utf-8"))
    [van] = [a for a in seed["assignments"] if a["kind"] == "vehicle"]
    assert van["value"] == "V12" and van["status"] == "draft"
    s = data.load_snapshot("sample")
    target = s.events[s.events["event_id"] == van["event_id"]].iloc[0]
    assert target["source_id"] == "SAMPLE00137" and target["start"] == pd.Timestamp("2026-12-16 09:00")
    off = [x for x in seed["availability_exceptions"] if x["status"] == "approved"]
    assert [(x["staff_id"], x["day"]) for x in off] == [("wren-glade", "2026-12-16")]  # on the 2:15 PM lesson
