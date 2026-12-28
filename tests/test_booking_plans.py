"""Booking and Sales see Roundup's plans, at the real time (roundup/views/availability.py, roundup/views/sales.py).

Find a time, a group schedule and Sales' open times for groups work on the page's own schedule (ctx.snap, with
Roundup's published plans in it, and drafts too for a role that publishes), with the time off approved in Roundup,
and never offer a time block that has already started, in sample mode too. Invented people and bookings; the page
tests read the sample (data/raw is pointed at an empty folder), on its own dates.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import catalog, data, planning, rules, ui
from roundup import config as C
from roundup import store as rstore
from roundup.views import availability
from tests.conftest import ev, events, person, resources_df, staff_df
from tests.test_pages import RUNNER, errors

WED = date(2026, 12, 9)  # winter, a weekday
NINE = "9:00–10:15 AM"   # Archery's first block


def _snap(evs: pd.DataFrame, staff: pd.DataFrame | None = None) -> SimpleNamespace:
    return SimpleNamespace(events=evs, staff=staff if staff is not None else _staff(), resources=resources_df())


def _staff() -> pd.DataFrame:
    return staff_df(person("pat-example", name="Pat Example"))  # an instructor in Recreation: Archery's pool


def _raw() -> pd.DataFrame:
    """The sources' schedule: one booking on another day, so Wednesday is free."""
    return events(ev("AR - Sample Club", start="2026-12-10 09:00", end="2026-12-10 10:15"))


def _block(found: pd.DataFrame, block: str = NINE, day: date = WED) -> dict:
    return found[(found["date"] == day) & (found["block"] == block)].iloc[0].to_dict()


def _find(key: str, snap, plans=None) -> pd.DataFrame:
    """Find a time for a group of 3 (one staff member) at Archery on Wednesday."""
    return availability._find("sample", 0.0, key, WED, WED, "AR", 3, "I", "day group", "", _snap=snap, _plans=plans)


def _duty(status: str = "published") -> pd.DataFrame:
    return pd.DataFrame([{"id": 1, "title": "Open the building", "kind": "opening", "department": "Recreation",
                          "day": WED.isoformat(), "start_time": "08:30", "end_time": "10:30", "staff_id": "pat-example",
                          "location": "The Ranch", "status": status}])


def _time_off(status: str = "approved", day: date = WED) -> pd.DataFrame:
    return pd.DataFrame([{"id": 1, "staff_id": "pat-example", "day": day.isoformat(), "start_time": None,
                          "end_time": None, "kind": "off", "status": status}])


# ---------------------------------------------------------------------------
# The page's own schedule, with Roundup's plans in it
# ---------------------------------------------------------------------------
def test_find_a_time_counts_a_published_duty_on_the_pages_schedule():
    raw = _block(_find("plans-test-raw", _snap(_raw())))
    assert (raw["staff_free"], raw["status"]) == (1, "Open")
    merged = planning.merge(_raw(), planning.Plans(duties=_duty()), _staff())  # as ui.load_planned lays it over
    planned = _block(_find("plans-test-duty", _snap(merged)))
    assert (planned["staff_free"], planned["status"]) == (0, "Blocked")
    assert planned["reasons"].startswith("No qualified staff free")


def test_find_a_time_leaves_out_time_off_approved_in_roundup():
    """planning.merge marks the lessons someone on time off is on, but adds no entry of its own, so Booking adds
    one: an approved day off counts as time off on the calendars does. Asked for and not yet approved, or on
    another day, it doesn't."""
    plans = planning.Plans(availability_exceptions=_time_off())
    assert _block(_find("plans-test-off", _snap(_raw()), plans))["staff_free"] == 0
    asked = planning.Plans(availability_exceptions=_time_off("proposed"))
    assert _block(_find("plans-test-asked", _snap(_raw()), asked))["staff_free"] == 1
    other = planning.Plans(availability_exceptions=_time_off(day=date(2026, 12, 10)))
    assert _block(_find("plans-test-other-day", _snap(_raw()), other))["staff_free"] == 1


def test_a_change_in_the_store_is_a_new_answer_never_the_kept_one(tmp_path):
    """The cache can't look at the schedule itself (the underscore keeps it out of the hash), so the key stands
    for it, as ui.load_planned keys the schedule: the store's fingerprint, which moves with every write, and
    whether drafts are in (only a role that publishes sees them)."""
    availability._find.clear()
    db = rstore.Store.open("sample", seed=tmp_path / "no-seed.json")  # an empty store: no plans yet

    def ctx(role: str) -> SimpleNamespace:
        key = ui.plans_key(db.fingerprint(), rstore.can(role, "publish"))  # before the plans, as ui.context reads it
        plans = planning.Plans.from_store(db)
        plans = plans if rstore.can(role, "publish") else plans.published_only()
        return SimpleNamespace(store=db, plans=plans, plans_key=key, can=lambda right: rstore.can(role, right),
                               snap=_snap(planning.merge(_raw(), plans, _staff())))

    before = availability._schedule(ctx("Group reservations"))
    assert before[0] == f"{db.fingerprint()}-pub"
    assert availability._schedule(ctx("Program manager"))[0] == f"{db.fingerprint()}-all"
    assert _block(_find(*before))["staff_free"] == 1
    duty = _duty("draft").drop(columns="id").iloc[0].to_dict()
    row = db.add("duties", "Program manager", "Open the building", created_by_role="Program manager", **duty)
    drafted = availability._schedule(ctx("Group reservations"))
    assert drafted[0] != before[0]
    assert _block(_find(*drafted))["staff_free"] == 1  # a draft isn't on Group reservations' schedule
    assert _block(_find(*availability._schedule(ctx("Program manager"))))["staff_free"] == 0  # it's on theirs
    db.publish("Program manager", "duties", [row], "Published")
    after = availability._schedule(ctx("Group reservations"))
    assert after[0] not in (before[0], drafted[0])
    assert _block(_find(*after))["staff_free"] == 0
    # The same key would have handed back the answer kept from before, whatever schedule came with it.
    assert _block(_find(before[0], after[1], after[2]))["staff_free"] == 1


def test_the_key_is_the_one_read_before_the_schedule_never_the_fingerprint_now(monkeypatch):
    """Keyed by the store's fingerprint now, a write landing after the page's schedule was loaded would keep the
    answer worked out on the schedule from before it under the new key, for every page after it until the next
    write. So the key is the one ui.context (and ui.fresh) read just before the plans, Context.plans_key: never
    newer than the schedule it stands for. Invented duties on the sample's store."""
    role = "Group reservations"
    db = rstore.Store.open("sample")
    key = ui.plans_key(db.fingerprint(), False)
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    ctx = ui.Context(snap, violations, attention, ui.View(role=role), WED, db, plans, db.version(), key)
    duty = _duty().drop(columns="id").iloc[0].to_dict()

    db.add("duties", "Program manager", "Invented: open the building", created_by_role="Program manager", **duty)
    assert ui.plans_key(db.fingerprint(), False) != key
    assert availability._schedule(ctx)[0] == key  # the schedule's own key, not the store's fingerprint now

    real = ui.load_planned

    def load(*args, **kwargs):  # another write lands after fresh read the key, before it reads the plans
        db.add("duties", "Program manager", "Invented: close the building", created_by_role="Program manager",
               **{**duty, "title": "Close the building", "start_time": "16:00", "end_time": "17:00"})
        return real(*args, **kwargs)

    monkeypatch.setattr(ui, "load_planned", load)
    read = ui.plans_key(db.fingerprint(), False)
    now = ui.fresh(ctx)
    assert now.plans_key == read != ui.plans_key(db.fingerprint(), False)  # older than the plans, never newer
    assert availability._schedule(now)[0] == read
    assert "Close the building" in set(now.snap.events["title"])  # the schedule has the write the key came before


def test_without_the_pages_schedule_it_reads_the_one_cached_for_every_page(monkeypatch):
    """No second copy of the schedule: _find without one reads ui._load with today's key, the entry ui.context
    loads for every page (without the key it was a copy of its own, every rule worked out again)."""
    asked = []

    def load(mode, stamp, today=""):
        asked.append((mode, stamp, today))
        return _snap(_raw()), None, None

    monkeypatch.setattr(ui, "_load", load)
    found = availability._find("sample", 41.5, "", WED, WED, "AR", 3, "I", "day group", "")
    assert asked == [("sample", 41.5, ui._today_key())]
    assert _block(found)["staff_free"] == 1


def test_a_program_out_of_season_on_every_day_says_when_it_runs():
    assert availability._out_of_season("CC", [WED, date(2026, 12, 10)]) == \
        "Challenge Course runs in Spring, Summer and Fall only."
    assert availability._out_of_season("CC", [date(2026, 11, 24), date(2026, 11, 25)]) == ""  # runs on the 24th
    assert availability._out_of_season("AR", [WED]) == ""
    assert availability._out_of_season("CC", []) == ""


# ---------------------------------------------------------------------------
# The pages, on the sample
# ---------------------------------------------------------------------------
@pytest.fixture
def sample(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def _at(monkeypatch, when: str):
    """Utah's clock set to `when` (inside the sample's weeks, so the sample shows that day)."""
    now = datetime.fromisoformat(when)
    monkeypatch.setattr(data, "mountain_now", lambda: now)


def _open(monkeypatch, page: str, role: str, **state) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def _plain(text: str) -> str:
    return str(text).replace("\u00a0", " ").replace("\u2060", "")


def _html_grid(at: AppTest, label: str) -> dict:
    """Booking's grid drawn as HTML (availability.grid_html, Sales' Open times for groups) as {(day, block): the
    cell's words}, "" for a block with no row (one that has started)."""
    [board] = [m.value for m in at.markdown if f"aria-label='{label}'" in m.value]
    out = {}
    for day, row in re.findall(r"<tr><th scope='row'>(.*?)</th>(.*?)</tr>", board, flags=re.S):
        for block, words in re.findall(r"<td data-label='([^']*)'[^>]*>(.*?)</td>", row, flags=re.S):
            out[(_plain(html.unescape(day)), _plain(html.unescape(block)))] = _plain(html.unescape(words)).strip()
    return out


def _cells(at: AppTest, days, code: str = "IC") -> dict:
    """Find a time's grid as {(day, block label): the cell's words} (each cell is a button keyed by its day and
    block)."""
    keys = {str(b.key): b for b in at.button if str(b.key or "").startswith("bkc_")}
    out = {}
    for d in days:
        for b in rules.candidate_blocks(code, C.BOOKING_TYPES[0]):
            end = f"_{ui.wkey(d, b['label'])}"
            found = [v for k, v in keys.items() if k.endswith(end)]
            if found:
                out[(d, b["label"])] = _plain(found[0].label).replace("\\", "")
    return out


def test_find_a_time_shows_the_schedule_with_roundups_published_plans(monkeypatch, sample):
    """Group reservations sees published plans (a role that can't publish never sees drafts): every open block's
    staff free in the grid is find_availability's on the sample with them in, which differs from the sources'."""
    _at(monkeypatch, "2026-12-17 07:00")  # Thursday morning, before the first block
    at = _open(monkeypatch, "availability", "Group reservations", booking_tab="Find a time")
    assert errors(at) == []
    snap = data.load_snapshot("sample")
    plans = planning.Plans.from_store(at.session_state["_rb_store_sample"]).published_only()
    merged = planning.merge(snap.events, plans, snap.staff)
    resources = planning.resources_with(snap.resources, merged, plans)
    first, last = date(2026, 12, 17), date(2026, 12, 30)  # the page's own dates: today and the 13 days after
    assert not any(planning.off_on(plans, d) for d in pd.date_range(first, last).date)  # merged is the whole story
    with catalog.using({}):
        want = rules.find_availability(merged, snap.staff, resources, first, last, "IC", 8, C.SUPPORT_LEVELS[0],
                                       C.BOOKING_TYPES[0])
        raw = rules.find_availability(snap.events, snap.staff, snap.resources, first, last, "IC", 8,
                                      C.SUPPORT_LEVELS[0], C.BOOKING_TYPES[0])
    got = _cells(at, pd.date_range(first, last).date)
    assert got and all(w.strip() for w in got.values())  # a word in every cell

    def open_words(found: pd.DataFrame) -> dict:
        return {(r["date"], r["block"]): f"{availability.mark_md(availability.OPEN_MARK)}Open · {int(r['staff_free'])} staff free"
                for r in found.to_dict("records") if r["status"] == "Open" and r["staff_free"] >= r["staff_needed"]}

    want_open, raw_open = open_words(want), open_words(raw)
    assert want_open and all(got[k].startswith(w) for k, w in want_open.items())
    assert {k for k, w in got.items() if w.startswith(availability.mark_md(availability.OPEN_MARK) + "Open")} == set(want_open)
    assert want_open != raw_open  # the sample's plans change some blocks, so this says something


def test_a_block_that_has_already_started_is_never_offered_in_sample_mode_either(monkeypatch, sample):
    """At 11:00 AM on the sample's Wednesday, neither Find a time nor Sales' open times for groups offers that
    day's 9:00 or 10:30 block; both still offer the afternoon's."""
    _at(monkeypatch, "2026-12-09 11:00")
    at = _open(monkeypatch, "availability", "Group reservations", booking_tab="Find a time")
    assert errors(at) == []
    today = _cells(at, [WED])
    assert today[(WED, "9:00–10:15 AM")] == today[(WED, "10:30–11:45 AM")] == availability.STARTED
    assert today[(WED, "12:45–2:00 PM")] != availability.STARTED
    assert not [b for b in at.button if str(b.key or "").startswith("bkc_open") and "Already" in b.label]

    at = _open(monkeypatch, "sales", "Group reservations", sales_tab="Open times for groups")
    assert errors(at) == []
    grid = _html_grid(at, "Open times for groups")  # Indoor Climbing's blocks, a day to a row
    assert grid[("Wed Dec 9", "9:00–10:15 AM")] == grid[("Wed Dec 9", "10:30–11:45 AM")] == ""
    assert grid[("Wed Dec 9", "12:45–2:00 PM")] != ""
    assert grid[("Thu Dec 10", "9:00–10:15 AM")] != ""  # tomorrow's morning is still there


def test_a_group_schedule_never_places_a_block_that_has_already_started(monkeypatch, sample):
    """The draft counts from now rounded up to the next quarter hour, which every block starts on: at 10:37 the
    10:30 block has started, so it is left out with the 9:00 one (rounding down kept it)."""
    _at(monkeypatch, "2026-12-09 10:37")
    cutoffs = []
    real = availability._plan

    def spy(*args, **kwargs):
        cutoffs.append(args[12])
        return real(*args, **kwargs)

    monkeypatch.setattr(availability, "_plan", spy)
    at = _open(monkeypatch, "availability", "Program manager", booking_tab="Build a group schedule",
               gb_preset="day-camp-week", gb_dates=(WED, WED), gb_weekdays=False, gb_per_day=6,
               gb_needs=pd.DataFrame([{"Program": "Indoor Climbing (IC)", "How many": 4, "When": "Any time"}]))
    assert errors(at) == []
    assert cutoffs == ["2026-12-09 10:45:00"]
    placed = [_plain(m.value) for m in at.markdown if m.value.startswith("✎ **")]
    assert placed  # the afternoon's blocks
    assert not [p for p in placed if "9:00–10:15 AM" in p or "10:30–11:45 AM" in p]


def test_a_group_schedule_on_days_gone_by_says_so(monkeypatch, sample):
    """Days that have passed (in sample mode too, now) get Find a time's words, not a "Couldn't place" for every
    activity."""
    _at(monkeypatch, "2026-12-09 11:00")
    monkeypatch.setattr(availability, "_plan", lambda *a, **k: pytest.fail("nothing to place on days gone by"))
    at = _open(monkeypatch, "availability", "Program manager", booking_tab="Build a group schedule",
               gb_preset="day-camp-week", gb_dates=(date(2026, 12, 7), date(2026, 12, 8)), gb_needs=pd.DataFrame(
                   [{"Program": "Indoor Climbing (IC)", "How many": 1, "When": "Any time"}]))
    assert errors(at) == []
    assert [i.value for i in at.info] == ["Those dates have already passed. Pick dates from today on."]
    assert not at.warning


def test_a_program_out_of_season_says_so_in_plain_words(monkeypatch, sample):
    """Challenge Course in December: one line saying when it runs and what to do, instead of a table of blocked
    blocks and "Nothing to show with this choice", and no count of its blocks that have started today beside it
    (it doesn't run then either)."""
    _at(monkeypatch, "2026-12-09 14:00")  # its 9:00 and 1:00 blocks today have started
    at = _open(monkeypatch, "availability", "Group reservations", booking_tab="Find a time")
    at.selectbox(key="avail_prog").set_value("CC")
    next(b for b in at.button if b.label == "Find open times").click()
    at.run()
    assert errors(at) == []
    season = "Challenge Course runs in Spring, Summer and Fall only."
    assert f"{season} Pick dates in its season, or another program." in [_plain(i.value) for i in at.info]
    assert not [m for m in at.metric if m.label == "Open"]  # no counts and no table of blocked blocks
    assert not [d for d in at.dataframe if "Qualified staff free" in d.value.columns]
    assert not [c for c in at.caption if "already started" in c.value]

    at = _open(monkeypatch, "sales", "Group reservations", sales_tab="Open times for groups")
    at.selectbox(key="sales_gt_prog").set_value("CC").run()
    assert errors(at) == []
    assert f"{season} Pick another program." in [_plain(i.value) for i in at.info]
    assert not [d for d in at.dataframe if "1:00–4:00 PM" in d.value.columns]  # no grid of blocked blocks


def test_sales_open_times_for_groups_are_bookings_own_answer(monkeypatch, sample):
    """Sales asks Find a time's question on the page's own schedule: a program manager's, drafts and all."""
    _at(monkeypatch, "2026-12-17 07:00")
    seen = []
    real = availability._find

    def spy(*args, **kwargs):
        seen.append((args[2], kwargs.get("_snap"), kwargs.get("_plans")))
        return real(*args, **kwargs)

    monkeypatch.setattr(availability, "_find", spy)
    at = _open(monkeypatch, "sales", "Program manager", sales_tab="Open times for groups")
    assert errors(at) == []
    [(key, snap, plans)] = seen
    assert key == f"{at.session_state['_rb_store_sample'].fingerprint()}-all"
    assert planning.draft_ids(snap.events)  # the seed's drafts are on a program manager's schedule
    assert plans is not None and not plans.duties.empty
