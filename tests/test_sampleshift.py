"""The sample follows today (roundup/sampleshift.py): sample mode reads a world built from the sample's two
template weeks, A (Dec 7-13, 2026) and B (Dec 14-20), taking turns week after week around today. Every test pins
today and builds its worlds under a temporary folder; the committed sample is never changed. Invented data
only."""
from __future__ import annotations

import json
import os
import shutil
from collections import Counter
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import catalog, data, planning, rulecache, rules, sample_store, sampleshift, skischema, store
from roundup.exports.common import SF_ID
from roundup.salesforce import settings as sf_settings
from roundup.salesforce.sample import SKI_BOOKING_PREFIX
from roundup.sources import metabase
from roundup.store import Store

ANCHOR_WEEK = date(2026, 12, 9)               # a Wednesday in template A's own week: the committed window
DEC18, DEC25 = date(2026, 12, 18), date(2026, 12, 25)   # Fridays: in template B's own week, then an A week
MAR10, MAR17 = date(2027, 3, 10), date(2027, 3, 17)     # Wednesdays across daylight saving time (Sun Mar 14)
FAR = MAR17  # its seed is planted the week after (Mon Mar 22, 2027, a B week, as the committed seed's)
SHIFT = 91   # days from template A to the A week of Mar 8, 2027


def _day(value) -> date:
    return pd.Timestamp(value).date()


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """world(today): the world for a pinned today, built once for this file under a temporary folder."""
    root = tmp_path_factory.mktemp("worlds")
    built: dict[date, SimpleNamespace] = {}

    def world(today: date) -> SimpleNamespace:
        if today not in built:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
                where = sampleshift.folder(today, root=root)
            assert where != C.SAMPLE_DIR
            built[today] = SimpleNamespace(today=today, root=root, folder=where,
                                           snap=data.load_snapshot("sample", folder=where))
        return built[today]

    return world


def _seed(today: date, root, monkeypatch) -> object:
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(today, time(9)))
    monkeypatch.setattr(data, "mountain_today", lambda: today)
    return sampleshift.seed_file(today, root=root)


@pytest.fixture(scope="module")
def seeded(worlds):
    """FAR's world with its own seed and rule results, made as the first page that week makes them."""
    w = worlds(FAR)
    with pytest.MonkeyPatch.context() as mp:
        seed = _seed(FAR, w.root, mp)
    return SimpleNamespace(**vars(w), seed=seed)


# ---------------------------------------------------------------------------
# How far, and the dates in a file's text
# ---------------------------------------------------------------------------
def test_weeks_ahead_puts_today_on_its_own_weekday_in_the_anchors_week():
    anchor = C.SAMPLE_ANCHOR_DATE
    assert sampleshift.weeks_ahead(anchor) == 0
    assert sampleshift.weeks_ahead(anchor + timedelta(days=6)) == 0
    assert sampleshift.weeks_ahead(anchor + timedelta(days=7)) == 1
    assert sampleshift.weeks_ahead(MAR10) == SHIFT // 7
    assert sampleshift.weeks_ahead(anchor - timedelta(days=30)) == 0  # never back before the anchor
    for today in (date(2027, 1, 5), MAR10, date(2027, 7, 4), date(2028, 2, 29)):
        start = anchor + timedelta(weeks=sampleshift.weeks_ahead(today))
        assert start.weekday() == 0 and start <= today < start + timedelta(days=7)


@pytest.mark.parametrize("before, days, after", [
    ("2026-12-08", 7, "2026-12-15"),
    ("2026-12-08T15:00:00", 7, "2026-12-15T15:00:00"),                    # naive: Utah wall time
    ("2026-12-08 15:00", 7, "2026-12-15 15:00"),
    ("2026-11-30T00:00:00Z", SHIFT, "2027-03-01T00:00:00Z"),              # a Salesforce date field
    # Instants keep their Utah wall time across daylight saving time: 2:45 PM stays 2:45 PM.
    ("2026-12-08T21:45:00.000+0000", 98, "2027-03-16T20:45:00.000+0000"),
    ("2026-12-09T12:00:00Z", 98, "2027-03-17T11:00:00Z"),
    ("2026-12-07T07:00-07:00", 98, "2027-03-15T07:00-06:00"),             # Utah's offset on the new date
    ("2027-03-10T00:00:00.000Z", 7, "2027-03-16T23:00:00.000Z"),         # a fraction: an instant (5 PM)
    ("2026-10-27T15:00:00.25+00:00", 7, "2026-11-03T16:00:00.25+00:00"),  # back to standard time
    ("2026-12-08T10:00:00-05:00", 7, "2026-12-15T10:00:00-05:00"),        # another zone keeps its offset
    ("Week of Dec 07", SHIFT, "Week of Mar 08"),                          # Equestrian sheet tabs
    ("Week of Dec 28", 7, "Week of Jan 04"),
    ("Week of Jan 04", 7, "Week of Jan 11"),
    ("Week of Dec 7", SHIFT, "Week of Mar 8"),
    ("Week of Dec 14", -14, "Week of Nov 30"),                            # a template B week moved back
    ("x,SAMPLE00001,Winter Session 1 (6 Weeks),2026-11-30T00:00:00,2027-01-04T00:00:00,True", 7,
     "x,SAMPLE00001,Winter Session 1 (6 Weeks),2026-12-07T00:00:00,2027-01-11T00:00:00,True"),
])
def test_shift_text_moves_every_kind_of_date(before, days, after):
    assert sampleshift.shift_text(before, days, C.SAMPLE_ANCHOR_DATE) == after


def test_shift_text_leaves_everything_else_alone():
    text = ('Appt-900001,a1WS00000000000001,"09:00:00.000Z",Room 101,2026-13-45,12026-12-081,Week of Dex 07,'
            "10:30am,Monoski")
    assert sampleshift.shift_text(text, 14) == text
    assert sampleshift.shift_text("2026-12-08T09:00:00Z", 0) == "2026-12-08T09:00:00Z"


# ---------------------------------------------------------------------------
# The weeks: which template each real week is, and the ids its copies get
# ---------------------------------------------------------------------------
def test_each_real_week_takes_its_template_and_ids_of_its_own():
    assert [sampleshift.week_index(d) for d in (date(2026, 11, 29), date(2026, 11, 30), C.SAMPLE_ANCHOR_DATE,
                                                date(2026, 12, 13), date(2026, 12, 14), DEC25, MAR17)] == \
        [-2, -1, 0, 0, 1, 2, 14]
    assert [k % sampleshift.TEMPLATES for k in (-1, 0, 1, 2, 13, 14)] == [1, 0, 1, 0, 1, 0]
    assert sampleshift.week_no(1) == sampleshift.week_no(0) + 1
    assert sampleshift.EPOCH + timedelta(weeks=sampleshift.week_no(0)) == C.SAMPLE_ANCHOR_DATE
    # A Salesforce record Id stays one: 18 characters, its own prefix, the week in the middle.
    week = sampleshift.week_no(14)
    tiled = sampleshift.tile_id("a1WS00000000000017", week)
    assert tiled == f"a1WS{week:05d}000000017" and SF_ID.match(tiled) and len(tiled) == 18
    assert SF_ID.match(sampleshift.tile_id("a1WS00000000017", week))  # a 15-character Id too
    assert sampleshift.tile_id("SAMPLE00001", week) == f"SAMPLE00001-W{week}"
    assert sampleshift.tile_id("R-S00006", week) != sampleshift.tile_id("R-S00006", week + 1)
    assert sampleshift.tile_id("", week) == "" and sampleshift.tile_id(None, week) is None
    # A row's home day, read as shift_text reads dates: an instant is its Utah date (6 PM is 1 AM UTC).
    assert sampleshift.home_day("2026-12-09T01:00:00.000+0000") == date(2026, 12, 8)
    assert sampleshift.home_day("2026-12-08T00:00:00Z") == date(2026, 12, 8)  # a Salesforce date field
    assert sampleshift.home_day("2026-12-08T23:30:00") == date(2026, 12, 8)  # Utah wall time
    assert sampleshift.home_day("2026-12-08") == date(2026, 12, 8)
    assert sampleshift.home_day("") is None and sampleshift.home_day("TBD") is None


def test_every_sample_file_is_tiled_copied_or_generated():
    """Each file in data/sample is in exactly one list, so a new sample file fails here until it is placed."""
    lists = (sampleshift.TILED, sampleshift.REKEYED, sampleshift.FOLLOW_TODAY, sampleshift.COPIED,
             sampleshift.WRITTEN, sampleshift.REBUILT, sampleshift.DERIVED)
    named = [name for names in lists for name in names]
    assert len(named) == len(set(named)), "a file is in two lists"
    files = sorted(p.relative_to(C.SAMPLE_DIR).as_posix() for p in C.SAMPLE_DIR.rglob("*") if p.is_file())
    assert files == sorted(named)
    assert sampleshift.DERIVED == (store.SEED_FILE, rulecache.RESULTS_FILE)
    assert set(sampleshift.REKEYED["salesforce/volunteer_signup_counts.json"][1:]) <= set(sampleshift.TILED)


# ---------------------------------------------------------------------------
# The world
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("today", [ANCHOR_WEEK, DEC18, MAR10])
def test_the_world_covers_the_weeks_around_today(worlds, today, monkeypatch):
    w = worlds(today)
    first = _monday(today) - timedelta(weeks=C.SAMPLE_WEEKS_BACK)
    end = _monday(today) + timedelta(weeks=C.SAMPLE_WEEKS_AHEAD + 1)
    assert w.snap.window == (first.isoformat(), end.isoformat())
    assert w.folder.parent == w.root / sampleshift.COPIES
    last = end - timedelta(weeks=1)
    assert w.folder.name == f"{sampleshift.signature()}-{first:%Y%m%d}-{last:%Y%m%d}-{today:%Y%m%d}"
    days = w.snap.events["start"].dt.date
    assert days.min() == first and days.max() < end
    monkeypatch.setattr(data, "mountain_today", lambda: today)
    assert data.app_today(w.snap.events, "sample", w.snap.window) == today
    # "As of" midnight of its day in Utah (sampleshift.as_of_today): every source alike.
    refreshed = sampleshift.as_of_today(today)
    assert w.snap.refreshed_at == refreshed and refreshed.startswith(f"{today.isoformat()}T00:00")
    assert {s.as_of for s in w.snap.salesforce.values()} == {refreshed} == {w.snap.ski_bookings_as_of}
    for name in [n for n in (*sampleshift.TILED, *sampleshift.REKEYED, *sampleshift.COPIED) if n.endswith(".json")]:
        assert json.loads((w.folder / name).read_text(encoding="utf-8"))["as_of"] == refreshed, name
    # The committed sample is untouched.
    committed = (C.SAMPLE_DIR / "refreshed_at.txt").read_text(encoding="utf-8")
    assert "window_start=2026-11-30" in committed and "refreshed_at=2026-12-07T07:00-07:00" in committed


def test_a_window_of_another_length_is_a_world_of_its_own(worlds, monkeypatch):
    """More weeks ahead (or back) builds a new world that same week, never the shorter one already built."""
    w = worlds(DEC18)
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    monkeypatch.setattr(C, "SAMPLE_WEEKS_AHEAD", C.SAMPLE_WEEKS_AHEAD + 1)
    longer = sampleshift.folder(DEC18, root=w.root)
    assert longer != w.folder and longer.parent == w.folder.parent
    snap = data.load_snapshot("sample", folder=longer)
    assert snap.window == (w.snap.window[0], (date.fromisoformat(w.snap.window[1]) + timedelta(weeks=1)).isoformat())
    assert snap.events["start"].max() > w.snap.events["start"].max()


def test_the_anchors_own_week_holds_the_committed_bookings(worlds, sample_snapshot):
    """Template A's and B's own weeks hold the sample's rows as committed, every column but the ids."""
    w = worlds(ANCHOR_WEEK)

    def rows(snap) -> Counter:
        e = snap.events
        e = e[(e["start"] >= pd.Timestamp("2026-12-07")) & (e["start"] < pd.Timestamp("2026-12-21"))]
        e = e.drop(columns=["event_id", "source_id", "web_link"])
        return Counter(e.astype(str).apply("|".join, axis=1))

    committed = rows(sample_snapshot)
    assert sum(committed.values()) > 400 and rows(w.snap) == committed


@pytest.mark.parametrize("first, second", [(DEC18, DEC25), (MAR10, MAR17)])
def test_a_date_keeps_its_bookings_and_ids_when_the_window_moves(worlds, first, second):
    """On every date both windows cover, the same bookings with the same ids: a plan made for next week is still
    on its booking after Monday."""
    a, b = worlds(first), worlds(second)
    lo = pd.Timestamp(max(a.snap.window[0], b.snap.window[0]))
    hi = pd.Timestamp(min(a.snap.window[1], b.snap.window[1]))
    assert (hi - lo).days == 7 * (C.SAMPLE_WEEKS_BACK + C.SAMPLE_WEEKS_AHEAD)

    def bookings(w) -> set:
        e = w.snap.events
        e = e[(e["start"] >= lo) & (e["start"] < hi)]
        # A school visit's source_id names its row in the file, and here that is the world's own file, which
        # starts on another week once the window moves. What plans hold is its event_id.
        source = e["source_id"].str.replace(r"^(school_district\.csv) row \d+$", r"\1", regex=True)
        return set(zip(e["event_id"], source, e["title"], e["start"], e["end"], e["staff"].map(tuple)))

    one, two = bookings(a), bookings(b)
    assert len(one) > 900 and one == two


def test_ids_are_unique_and_salesforce_ids_stay_valid(worlds):
    w = worlds(DEC18)
    assert not w.snap.events["event_id"].duplicated().any()
    for name, spec in sampleshift.TILED.items():
        if not name.endswith(".csv"):
            continue
        rows = pd.read_csv(w.folder / name, dtype=str, keep_default_na=False)
        for column in spec.ids:
            assert rows[column].is_unique, (name, column)
    tiled = {}
    for name, spec in sampleshift.TILED.items():
        if not name.endswith(".json"):
            continue
        template = json.loads((C.SAMPLE_DIR / name).read_text(encoding="utf-8"))["records"]
        records = tiled[name] = json.loads((w.folder / name).read_text(encoding="utf-8"))["records"]
        ids = [r["Id"] for r in records]
        assert ids and len(ids) == len(set(ids)), name
        # A Salesforce record Id stays one, 18 characters with its object's prefix; any other id gets the week.
        prefixes = {r["Id"][:3] for r in template if SF_ID.match(r["Id"])}
        others = {r["Id"] for r in template if not SF_ID.match(r["Id"])}
        for i in ids:
            assert (SF_ID.match(i) and len(i) == 18 and i[:3] in prefixes) or i.rsplit("-W", 1)[0] in others, i
        assert all(r["attributes"]["url"].endswith(f"/{r['Id']}") for r in records), name
        if "Name" in spec.ids:
            assert len({r["Name"] for r in records}) == len(records), name
    # Every sign-up count is a tiled shift's, one each; the shifts still point at the same opportunities.
    shifts = tiled["salesforce/volunteer_occurrences.json"]
    counts = json.loads((w.folder / "salesforce/volunteer_signup_counts.json").read_text(encoding="utf-8"))
    assert sorted(r["Occurrence__c"] for r in counts["records"]) == sorted(r["Id"] for r in shifts)
    assert counts["totalSize"] == len(shifts)
    template = json.loads((C.SAMPLE_DIR / "salesforce/volunteer_occurrences.json").read_text(encoding="utf-8"))
    for field in ("Volunteer_Opportunity__c", "Location__c", "Volunteer_Coordinator__c"):
        assert {r[field] for r in shifts} == {r[field] for r in template["records"]}
    # A lodge stay is the same reservation in the Metabase copy and in GoMeddo's.
    lodge = pd.read_csv(w.folder / "lodge.csv", dtype=str, keep_default_na=False)["name"]
    rooms = {r["Name"] for r in tiled["salesforce/gomeddo_reservations.json"]
             if r["B25__Resource__r"]["B25__Resource_Type__r"]["Name"] in C.GOMEDDO_LODGE_RESOURCE_TYPES}
    assert set(lodge) == rooms and lodge.is_unique


def test_each_week_is_its_template_week_moved(worlds, sample_snapshot):
    """A full A week and a full B week have exactly the rule hits of the committed Dec 7 and Dec 14 weeks (25 and 13
    when this was written), so every week shows its conflicts."""
    w = worlds(DEC25)  # Dec 14 to Jan 17: Dec 21 is an A week inside it, Dec 28 a B week

    def by_week(snap) -> dict[date, Counter]:
        found = rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window)
        out: dict[date, Counter] = {}
        for rule, severity, day in zip(found["rule_id"], found["severity"], found["date"]):
            out.setdefault(_monday(_day(day)), Counter())[(rule, severity)] += 1
        return out

    committed, tiled = by_week(sample_snapshot), by_week(w.snap)
    a, b = committed[date(2026, 12, 7)], committed[date(2026, 12, 14)]
    assert sum(a.values()) and sum(b.values()) and a != b
    assert tiled[date(2026, 12, 21)] == a and tiled[date(2026, 12, 28)] == b


def test_the_planted_closures_come_with_their_weeks(worlds):
    """Closed is closed, every week: MPR2's closure (template A's Thursday), the school district's day MPR2 and MPR3
    are unavailable (template B's Wednesday) and the center's (template B's Sunday) come in each week of their
    template, each with an id of its own. MPR2's is still a room_closed hit on that Thursday's Archery lesson and the
    school district's one on each of MPR3's bookings that Wednesday, never one side of a double-booking."""
    w = worlds(DEC25)  # Dec 14 to Jan 17: A weeks and B weeks
    ev = w.snap.events
    shut = ev[ev["event_type"] == "closure"]
    assert shut["event_id"].is_unique
    want = []
    for k in sampleshift.window(DEC25):
        monday = sampleshift.monday(C.SAMPLE_ANCHOR_DATE) + timedelta(weeks=k)
        if k % 2 == 0:
            want.append(("CLOSED - MPR2: floor refinishing", monday + timedelta(days=3), ("MPR2",)))
        else:
            want.append(("Unavailable: MPR2, MPR3", monday + timedelta(days=2), ("MPR2", "MPR3")))
            want.append(("CLOSED - Building maintenance", monday + timedelta(days=6), ()))
    got = sorted((t, _day(s), tuple(r)) for t, s, r in zip(shut["title"], shut["start"], shut["rooms"]))
    assert got == sorted(want)
    hits = rules.check_room_closed(ev, w.snap.resources)
    thursdays = sorted(d for t, d, _ in want if t.startswith("CLOSED - MPR2"))
    assert sorted(_day(h.date) for h in hits if h.subject == "MPR2") == thursdays
    wednesdays = sorted(d for t, d, _ in want if t.startswith("Unavailable"))
    assert sorted({_day(h.date) for h in hits if h.subject == "MPR3"}) == wednesdays
    assert {h.subject for h in hits} == {"MPR2", "MPR3"}
    doubles = rules.check_room_double_booking(ev, w.snap.resources)
    assert not any(set(h.event_ids) & set(shut["event_id"]) for h in doubles)
    # Booking skips each Sunday the center is closed, and says why.
    sundays = [d for t, d, _ in want if "Building" in t]
    closed = rules.closed_days(sundays[0], sundays[-1], ev)
    assert {d: closed[d] for d in sundays} == {d: ("Closed", "Building maintenance") for d in sundays}


def test_a_red_day_closes_booking_only_and_its_bookings_show_everywhere(worlds, monkeypatch):
    """Christmas Day is a red day (TO CONFIRM): Booking never offers it, and nothing else changes. The world's ski
    lessons on Fri Dec 25 keep showing as on any other day, never hidden and never flagged for the red day: the same
    rule hits, the same open needs (Open needs and Assignments' Needs someone), the same TV boards (?board=tv, its
    Shifts to pick up band, ?board=ski-tv and its band of days that need an instructor)."""
    from roundup import needs, tv
    w = worlds(DEC25)
    snap = w.snap
    week = snap.events[(snap.events["start"].dt.date >= date(2026, 12, 21))
                       & (snap.events["start"].dt.date <= date(2026, 12, 27))]
    now = datetime.combine(DEC25, time(7, 0))
    monkeypatch.setattr(rulecache, "ENABLED", False)  # every answer worked out again, never one kept from before

    def everything() -> dict:
        hits = rules.run_all_checks(week, snap.staff, snap.resources, snap.window, today=DEC25)
        return {"hits": sorted(map(str, hits[["rule_id", "date", "subject", "message"]].to_dict("records"))),
                "needs": needs.open_needs(snap.events, DEC25, DEC25).to_dict("records"),
                "tv": tv.board_for(snap.events, snap.staff, now),
                "band": tv.open_shifts(snap.events, now, ski_volunteers=snap.ski_volunteers),
                "ski-tv": tv.ski_board(snap.events, snap.staff, now, snap.ski_rows)}

    assert C.RED_DAYS.get("12-25") == "Christmas Day"
    assert rules.closed_days(DEC25, DEC25) == {DEC25: ("Closed", "Christmas Day")}  # Booking skips it
    red = everything()
    monkeypatch.setattr(C, "RED_DAYS", {})
    assert rules.closed_days(DEC25, DEC25) == {}
    assert everything() == red  # with or without the red day, every other answer is the same
    # And the day is a working day there: its lessons, the ones with no instructor among them, are all listed.
    xmas = [n for n in red["needs"] if n["kind"] == "instructor"]
    assert xmas and all(n["date"] == DEC25 for n in red["needs"])
    assert red["tv"].day == DEC25 and red["tv"].rows and red["ski-tv"].day == DEC25 and red["ski-tv"].rows
    assert {n["event_id"] for n in xmas} & {r.event_id for r in red["ski-tv"].needs}
    assert any(line.day == DEC25 for line in red["ski-tv"].days)
    assert not [h for h in red["hits"] if "Christmas" in h]


def test_staff_and_resources_do_not_change_with_the_window(worlds):
    a, b = worlds(DEC18), worlds(DEC25)
    assert [sampleshift.week_index(date.fromisoformat(w.snap.window[0])) % 2 for w in (a, b)] == [0, 1]
    columns = ["staff_id", "name", "department", "role", "hourly"]

    def staff(w):
        return w.snap.staff[columns].sort_values("staff_id").reset_index(drop=True)

    def resources(w):
        return w.snap.resources.sort_values("resource_id").reset_index(drop=True)

    assert len(staff(a)) > 30
    pd.testing.assert_frame_equal(staff(a), staff(b))
    pd.testing.assert_frame_equal(resources(a), resources(b))


def test_rows_outside_the_template_weeks_are_left_out_by_name(worlds, sample_snapshot):
    """Of the bookings on the template weeks' days, the world leaves out exactly the three that start before
    template A: the six-week session banner, a lodge resident's stay and a Sunday-to-Tuesday ski training."""
    w = worlds(ANCHOR_WEEK)  # Nov 30 to Jan 3: the committed sample's window
    lo, hi = pd.Timestamp("2026-12-07"), pd.Timestamp("2026-12-21")

    def on_the_template_days(snap) -> Counter:
        e = snap.events[(snap.events["start"] < hi) & (snap.events["end"] > lo)]
        return Counter(zip(e["source"], e["title"], e["start"], e["end"]))

    committed, world = on_the_template_days(sample_snapshot), on_the_template_days(w.snap)
    gone = sorted((source, title) for source, title, _, _ in (committed - world).elements())
    assert gone == [("lodge", "Lodge Room 201 – Resident"), ("outlook", "New Hire Ski Training"),
                    ("outlook", "Winter Session 1 (6 Weeks)")]
    assert not world - committed
    # Lodge rooms are listed from stays: the rooms only the left-out stays used aren't in the world.
    left_out = set(sample_snapshot.resources["resource_id"]) - set(w.snap.resources["resource_id"])
    assert left_out == {"Lodge Room 104", "Lodge Room 105", "Lodge Room 201"}
    assert not set(w.snap.resources["resource_id"]) - set(sample_snapshot.resources["resource_id"])
    # A Sunday-to-Wednesday stay comes once each A week, and never runs into its next copy.
    ev = w.snap.events
    stays = ev[(ev["source"] == "lodge") & (ev["start"].dt.weekday == 6) & (ev["end"].dt.weekday == 2)]
    stays = stays.sort_values("start")
    a_weeks = [k for k in sampleshift.window(ANCHOR_WEEK) if k % 2 == 0]
    assert [sampleshift.week_index(d) for d in stays["start"].dt.date] == a_weeks
    assert stays["event_id"].is_unique and (stays["start"].iloc[1:].values >= stays["end"].iloc[:-1].values).all()


def test_the_world_reads_only_data_sample(tmp_path, monkeypatch):
    """Built from data/sample only: with every file name the sample has also in the real data folder, marked,
    nothing of the real folder gets into the world, and nothing there changes."""
    raw = tmp_path / "raw"
    mark = "INVENTED-MARK-not-from-data-sample"
    for path in C.SAMPLE_DIR.rglob("*"):
        if path.is_file():
            copy = raw / path.relative_to(C.SAMPLE_DIR)
            copy.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".json":
                copy.write_text(json.dumps({"as_of": mark, "records": [{"Id": mark, "Name": mark}]}), encoding="utf-8")
            else:
                copy.write_text(path.read_text(encoding="utf-8").replace("Sample", mark) + f"\n{mark}\n",
                                encoding="utf-8")
    (raw / "manual").mkdir()
    (raw / "manual" / "handson.csv").write_text(f"date,shift\n2026-12-08,{mark}\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in raw.rglob("*") if p.is_file()}
    monkeypatch.setattr(C, "RAW_DIR", raw)
    monkeypatch.setattr(C, "MANUAL_DIR", raw / "manual")
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    where = sampleshift.folder(DEC18, root=tmp_path / "worlds")
    built = [p for p in where.rglob("*") if p.is_file()]
    assert where.parent.parent == tmp_path / "worlds" and len(built) > 15
    assert not [p.name for p in built if mark in p.read_text(encoding="utf-8")]
    assert {p: p.read_bytes() for p in raw.rglob("*") if p.is_file()} == before


def test_world_id_ignores_line_endings_and_derived_files(tmp_path, monkeypatch):
    copy = tmp_path / "sample"
    shutil.copytree(C.SAMPLE_DIR, copy)
    monkeypatch.setattr(C, "SAMPLE_DIR", copy)
    first = sampleshift.world_id()
    texts = [p for p in copy.rglob("*") if p.is_file() and p.suffix in (".csv", ".json", ".txt")]
    for path in texts:  # a Linux checkout
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    assert sampleshift.world_id() == first
    for path in texts:  # a Windows checkout
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert sampleshift.world_id() == first
    # The store seed, the rule results and the ski copies are made from the rest: new ones never make a new world.
    (copy / store.SEED_FILE).write_text("{}", encoding="utf-8")
    (copy / rulecache.RESULTS_FILE).unlink()
    shutil.rmtree(copy / "snapshots")
    assert sampleshift.world_id() == first
    # A changed booking does, and so does a new way of tiling.
    lodge = copy / "lodge.csv"
    lodge.write_bytes(lodge.read_bytes().replace(b"R-S00006", b"R-S000016"))
    changed = sampleshift.world_id()
    assert changed != first
    monkeypatch.setattr(sampleshift, "TILING_VERSION", sampleshift.TILING_VERSION + 1)
    assert sampleshift.world_id() not in (first, changed)


# ---------------------------------------------------------------------------
# The ski sheet's and the ski bookings' two copies (REBUILT)
# ---------------------------------------------------------------------------
def _stamp(folder) -> dict[str, str]:
    lines = (folder / "refreshed_at.txt").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def _copy(folder, source: str, n: int) -> pd.DataFrame:
    return pd.read_csv(folder / f"snapshots/{source}/{n}.csv", dtype=str, keep_default_na=False)


def _ahead(rec, now: pd.Timestamp) -> float:
    """Hours from `now` to the lesson's start (its half day's when it has none), Utah wall time."""
    clock = rec["start"] or {"AM": "09:00", "PM": "12:30"}[rec["half"]]
    return (pd.Timestamp(f"{rec['date']} {clock}") - now) / pd.Timedelta(hours=1)


def _on_grid(rec) -> bool:
    return rec["below_grid"] != "1" and rec["status"] != "cancelled"


@pytest.mark.parametrize("today", [None, DEC18, DEC25, MAR10, MAR17])
def test_every_world_has_the_ski_copies_with_each_change_in_the_week_of_its_as_of(worlds, today):
    """The ski sheet's and the ski bookings' two copies are each world's own (the committed sample's too): six hours
    apart, the second at the world's "as of" and exactly its files, the first with what changed since taken back
    out, so the changes the audit looks for land on lessons just ahead in an A week and a B week, before daylight
    saving time starts (Sun Mar 14, 2027) and after."""
    folder = C.SAMPLE_DIR if today is None else worlds(today).folder
    stamp = _stamp(folder)
    now = pd.Timestamp(stamp["refreshed_at"]).tz_convert(C.TIMEZONE).tz_localize(None)
    if today is None:  # the committed sample: as of its Monday at 7 AM
        assert now.hour == 7 and now.weekday() == 0
    else:  # a world: as of midnight its day, Utah's time either side of the change
        assert stamp["refreshed_at"] == sampleshift.as_of_today(today) and now == pd.Timestamp(today)
    s1, s2, b1, b2 = (_copy(folder, source, n) for source in ("ski", "ski_bookings") for n in (1, 2))
    before, after = (now - sampleshift.SNAPSHOT_GAP).isoformat(), now.isoformat()
    assert [set(f[skischema.TAKEN_AT]) for f in (s1, s2, b1, b2)] == [{before}, {after}, {before}, {after}]
    assert list(s2.columns) == [skischema.TAKEN_AT, *skischema.SHEET_COLUMNS]
    assert list(b2.columns) == [skischema.TAKEN_AT, *skischema.BOOKING_COLUMNS]

    # The second copy is the world's sheet and bookings as they are.
    sheet = pd.read_csv(folder / C.SKI_SCHEDULE_FILE, dtype=str, keep_default_na=False)
    assert s2.drop(columns=skischema.TAKEN_AT).equals(sheet[list(skischema.SHEET_COLUMNS)])
    body = json.loads((folder / "salesforce/ski_bookings.json").read_text(encoding="utf-8"))
    assert body["as_of"] == stamp["refreshed_at"] and body["totalSize"] == len(body["records"]) == len(b2)
    assert b2["record_id"].tolist() == [r["Id"] for r in body["records"]]
    assert b2["booking_key"].tolist() == [r["booking_key"] for r in body["records"]]
    assert b2["record_id"].is_unique and b2["booking_key"].is_unique
    # A Salesforce record Id in every world: 18 characters with the invented object's prefix.
    assert all(SF_ID.match(i) and len(i) == 18 and i[:3] == SKI_BOOKING_PREFIX[:3] for i in b2["record_id"])

    # Only lessons change: every other row of the sheet is in both copies as it is.
    def others(f):
        return f.loc[f["kind"] != "lesson"].drop(columns=skischema.TAKEN_AT).reset_index(drop=True)

    assert others(s1).equals(others(s2))
    key = ["pkey", "date", "half"]  # a lesson's key in the audit's comparison
    l1, l2 = (f.loc[f["kind"] == "lesson"].drop(columns=skischema.TAKEN_AT).set_index(key) for f in (s1, s2))
    assert l1.index.is_unique and l2.index.is_unique
    k1, k2 = (b.drop(columns=skischema.TAKEN_AT).set_index("booking_key") for b in (b1, b2))
    week_end = now.normalize() + pd.Timedelta(days=7)

    def lesson(k) -> dict:
        return dict(zip(key, k)) | l2.loc[k].to_dict()

    def booking_of(k) -> pd.Series:
        found = k2.loc[(k2["pkey"] == k[0]) & (k2["date"] == k[1]) & (k2["half"] == k[2])]
        assert len(found) == 1, k
        return found.iloc[0]

    # Booked since: one lesson and its booking are new, made between the two copies. Nothing went away.
    added = l2.index.difference(l1.index)
    assert len(added) == 1 and not len(l1.index.difference(l2.index))
    new = booking_of(added[0])
    assert set(k2.index) - set(k1.index) == {new.name} and set(k1.index) <= set(k2.index)
    made = pd.Timestamp(new["created"])
    made = made.tz_convert(C.TIMEZONE).tz_localize(None) if made.tzinfo else made
    assert now - sampleshift.SNAPSHOT_GAP < made <= now
    assert 0 < _ahead(lesson(added[0]), now) and pd.Timestamp(added[0][1]) < week_end

    # The sheet: three instructors swapped, a lesson moved below the grid as cancelled, a row turned pink (offered).
    # Inside the rule's hours is 24 hours or more ahead when the sample has a lesson there, else sooner (a Friday's
    # Deer Valley lesson at 9:30 AM, seen at midnight): the test of each day of a week, below, says which.
    both = l1.index.intersection(l2.index)
    changed = {k: {c for c in l2.columns if l1.at[k, c] != l2.at[k, c]} for k in both}
    changed = {k: cols for k, cols in changed.items() if cols}
    swaps = sorted((l2.at[k, "resort"], "inside" if 0 < _ahead(lesson(k), now) <= C.SKI_DV_CHANGE_HOURS else
                    "past" if _ahead(lesson(k), now) > C.SKI_DV_CHANGE_HOURS + 6 else "?")
                   for k, cols in changed.items() if "instructor" in cols)
    assert swaps == [("CY", "inside"), (C.SKI_DV_CODE, "inside"), (C.SKI_DV_CODE, "past")]
    for k in (k for k, cols in changed.items() if "instructor" in cols):
        assert changed[k] == {"instructor"} and l1.at[k, "instructor"] and l2.at[k, "instructor"]
        assert pd.Timestamp(k[1]) < week_end
    moved = [k for k, cols in changed.items() if "below_grid" in cols]
    assert len(moved) == 1 and _on_grid(l1.loc[moved[0]]) and not _on_grid(l2.loc[moved[0]])
    assert l2.at[moved[0], "below_grid"] == "1" and _ahead(lesson(moved[0]), now) > 24
    gone = booking_of(moved[0])
    assert k1.at[gone.name, "status"] == "Registered" and gone["status"].startswith("Cancelled")
    pink = [k for k, cols in changed.items() if cols == {"fill"}]
    assert len(pink) == 1 and (l1.at[pink[0], "fill"], l2.at[pink[0], "fill"]) == ("", "offered")
    assert booking_of(pink[0])["status"] == "Waitlist Scheduled" and _ahead(lesson(pink[0]), now) > 24
    assert len(changed) == 5  # nothing else on the sheet changed

    # Salesforce: a waitlist offer taken, a start and a resort changed (from what the sheet has), a booking more than
    # SKI_UNALERTED_DAYS days out moved into Priority Booking; the cancelled one above. Nothing else changed.
    common = k1.index.intersection(k2.index)
    fields = {b: {c for c in k2.columns if k1.at[b, c] != k2.at[b, c]} for b in common}
    fields = {b: cols for b, cols in fields.items() if cols}
    assert sorted(map(sorted, fields.values())) == [["resort"], ["section"], ["start"], ["status"], ["status"]]
    rows = {b: l2.loc[(k2.at[b, "pkey"], k2.at[b, "date"], k2.at[b, "half"])] for b in fields if b != gone.name}
    for b, cols in fields.items():
        was, now_is = k1.loc[b], k2.loc[b]
        ahead = _ahead(now_is.to_dict() | {"date": now_is["date"]}, now)
        if cols == {"status"} and b != gone.name:
            assert (was["status"], now_is["status"]) == ("Waitlist Scheduled", "Waitlist Registered")
            assert rows[b]["fill"] == "offered" and ahead > 24
        elif cols == {"start"}:
            assert was["start"] == rows[b]["start"] != now_is["start"] and ahead > 24
        elif cols == {"resort"}:
            assert was["resort"] == rows[b]["resort"] != now_is["resort"] and ahead > 24
        elif cols == {"section"}:
            assert (was["section"], now_is["section"]) == ("Single", "Priority Booking")
            assert ahead > 24 * C.SKI_UNALERTED_DAYS


def test_the_committed_ski_copies_are_made_from_the_committed_files(tmp_path):
    """data/sample's two copies are what ski_snapshots makes of its sheet and bookings, as every world's are."""
    for name in (C.SKI_SCHEDULE_FILE, "salesforce/ski_bookings.json", "refreshed_at.txt"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(C.SAMPLE_DIR / name, tmp_path / name)
    written = sampleshift.ski_snapshots(tmp_path, _stamp(tmp_path)["refreshed_at"])
    assert sorted(written) == sorted(sampleshift.REBUILT)

    def text(path) -> bytes:
        return path.read_bytes().replace(b"\r\n", b"\n")

    for name in sampleshift.REBUILT:
        assert text(tmp_path / name) == text(C.SAMPLE_DIR / name), name
    # Without the sheet or the bookings there is nothing to copy.
    (tmp_path / C.SKI_SCHEDULE_FILE).unlink()
    assert sampleshift.ski_snapshots(tmp_path / "x", _stamp(tmp_path)["refreshed_at"]) == {}
    assert sampleshift.ski_snapshots(tmp_path, _stamp(tmp_path)["refreshed_at"]) == {}


def test_the_ski_changes_land_in_the_days_after_each_days_as_of(tmp_path, monkeypatch):
    """A world a day, as of its midnight: every day of a week its ski copies have one lesson booked since the first
    copy, a day to a week ahead, and Monday to Friday one Deer Valley instructor swap seen less than
    SKI_DV_CHANGE_HOURS before its lesson (AUD-12): 24 hours or more ahead where the sample has such a lesson, else
    the soonest that day (Tuesday at 1:00 PM, Friday at 9:30 AM). The sample's Deer Valley lessons with an
    instructor are on Tuesday, Thursday and Friday, so on a Saturday or a Sunday there is none to swap."""
    from roundup import skiaudit, snapshots
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    hits, booked = {}, {}
    for n in range(7):
        day = date(2026, 12, 21) + timedelta(days=n)  # an A week, Monday to Sunday
        where = sampleshift.folder(day, root=tmp_path)
        now = pd.Timestamp(day)
        hits[f"{day:%a}"] = [c["hours"] for found in skiaudit._dv_changes(snapshots.load("ski", where),
                                                                           C.SKI_DV_CHANGE_HOURS).values()
                             for c in found]
        key = ["pkey", "date", "half"]
        s1, s2 = (_copy(where, "ski", i) for i in (1, 2))
        l1, l2 = (f.loc[f["kind"] == "lesson"].set_index(key) for f in (s1, s2))
        booked[f"{day:%a}"] = [_ahead(dict(zip(key, k)) | l2.loc[k].to_dict(), now)
                               for k in l2.index.difference(l1.index)]
    assert {d: len(h) for d, h in hits.items()} == {"Mon": 1, "Tue": 1, "Wed": 1, "Thu": 1, "Fri": 1, "Sat": 0,
                                                    "Sun": 0}
    assert all(0 < h < C.SKI_DV_CHANGE_HOURS for found in hits.values() for h in found)
    assert hits["Tue"][0] < 24 and hits["Fri"][0] < 24 and hits["Wed"][0] >= 24  # the same day's, when it must
    assert all(len(b) == 1 and 24 < b[0] <= 24 * 7 for b in booked.values()), booked


@pytest.mark.parametrize("today", [DEC25, MAR17])
def test_nothing_in_a_world_is_booked_or_asked_after_its_as_of(worlds, today):
    """Tiling moves a ski booking's "created" and a lesson coverage request's "requested_on" with its week, so in
    the weeks ahead they would fall after the world's "as of": each goes back by whole weeks (its weekday and time
    kept), and one lesson is booked an hour before it, the one the ski copies find booked since the first copy."""
    w = worlds(today)
    now = pd.Timestamp(today)
    week = pd.Timedelta(days=7)

    def tiled(when: str, day: str) -> pd.Timestamp:
        """A template time as tiling puts it in the copy for the real week of `day`."""
        k = sampleshift.week_index(date.fromisoformat(day))
        return pd.Timestamp(when) + pd.Timedelta(days=7 * (k - k % sampleshift.TEMPLATES))

    body = json.loads((w.folder / "salesforce/ski_bookings.json").read_text(encoding="utf-8"))
    template = {r["booking_key"]: r for r in json.loads(
        (C.SAMPLE_DIR / "salesforce/ski_bookings.json").read_text(encoding="utf-8"))["records"]}
    made = {r["booking_key"]: pd.Timestamp(r["created"]) for r in body["records"] if r["created"]}
    assert len(made) == len(body["records"]) and max(made.values()) == now - pd.Timedelta(hours=1)
    new = [k for k, t in made.items() if t > now - sampleshift.SNAPSHOT_GAP]
    assert len(new) == 1  # booked an hour before the "as of"
    moved = 0
    for rec in body["records"]:
        k = rec["booking_key"]
        if k in new:
            continue
        put = tiled(template[k.rsplit("-W", 1)[0]]["created"], rec["date"])
        assert made[k] <= put and (put - made[k]) % week == pd.Timedelta(0), k  # back by whole weeks, or as tiled
        moved += made[k] < put
    assert moved
    cover = pd.read_csv(w.folder / C.SKI_COVERAGE_FILE, dtype=str, keep_default_na=False)
    assert len(cover) and (pd.to_datetime(cover["requested_on"]).dt.date < today).all()
    committed = pd.read_csv(C.SAMPLE_DIR / C.SKI_COVERAGE_FILE, dtype=str, keep_default_na=False)
    committed = committed.set_index("request_id")
    moved = 0
    for rid, day, on in zip(cover["request_id"], cover["day"], cover["requested_on"]):
        put = tiled(committed.at[rid.rsplit("-W", 1)[0], "requested_on"], day)
        assert pd.Timestamp(on) <= put and (put - pd.Timestamp(on)) % week == pd.Timedelta(0), rid
        moved += pd.Timestamp(on) < put
    assert moved


# ---------------------------------------------------------------------------
# The world's store seed and rule results
# ---------------------------------------------------------------------------
def _seed_ids(seed_path) -> set[str]:
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    return {r["event_id"] for rows in seed.values() for r in rows if isinstance(r, dict) and r.get("event_id")}


def test_the_worlds_seed_fits_its_snapshot(seeded):
    assert seeded.seed.parent == seeded.folder and seeded.seed.name.startswith("store_seed-")
    ids = _seed_ids(seeded.seed)
    assert ids and ids <= set(seeded.snap.events["event_id"])
    seed = json.loads(seeded.seed.read_text(encoding="utf-8"))
    week = _monday(FAR) + timedelta(days=7)  # planted in the week after today's
    assert {r["day"] for r in seed["duties"]} <= {str(week + timedelta(days=i)) for i in range(5)}
    assert {r["source_as_of"] for r in seed["change_requests"]} == {f"{week - timedelta(days=7)}T07:00"}
    db, committed = Store.open("sample", seed=seeded.seed), Store.open("sample", seed=C.SAMPLE_DIR / store.SEED_FILE)
    assert {t for t in store.TABLES if len(db.rows(t))} == {t for t in store.TABLES if len(committed.rows(t))}
    # The same three planted conflicts as the committed sample (tests/test_store.py).
    s = seeded.snap
    plans = planning.Plans.from_store(db)
    merged = planning.merge(s.events, plans, s.staff)
    found = rules.run_all_checks(merged, s.staff, planning.resources_with(s.resources, merged, plans), s.window,
                                 plans=plans)
    base = rules.run_all_checks(s.events, s.staff, s.resources, s.window)
    new = found[~found["key"].isin(set(base["key"])) & (found["severity"] == "conflict")]
    assert sorted(new["rule_id"]) == ["horse_unavailable", "on_time_off", "vehicle_double_booked"]


def test_a_seed_planted_on_an_a_week_fits_its_world_too(worlds, monkeypatch):
    """Mar 10, 2027 is in a B week, so its seed is planted on the A week after it. The van draft is never put on
    what the rules take for the van's own trip (rules.same_trip: every invented organization is "Sample ...", so
    two share a word), where it would be a double-booking nothing flags; an A week has no other group out with
    the van, so its seed plants no van draft, and its planted conflicts are the other two."""
    w = worlds(MAR10)
    monkeypatch.setattr(sampleshift, "_save_rule_results", lambda *a: None)  # only the seed, here
    seed = _seed(MAR10, w.root, monkeypatch)
    week = _monday(MAR10) + timedelta(days=7)
    assert sampleshift.week_index(week) % 2 == 0
    ids = _seed_ids(seed)
    assert ids and ids <= set(w.snap.events["event_id"])
    planted = json.loads(seed.read_text(encoding="utf-8"))
    duties = planted["duties"]
    assert duties and {r["day"] for r in duties} <= {str(week + timedelta(days=i)) for i in range(5)}
    assert not [a for a in planted["assignments"] if a["kind"] == "vehicle"]
    s = w.snap
    plans = planning.Plans.from_store(Store.open("sample", seed=seed))
    merged = planning.merge(s.events, plans, s.staff)
    found = rules.run_all_checks(merged, s.staff, planning.resources_with(s.resources, merged, plans), s.window,
                                 plans=plans)
    base = rules.run_all_checks(s.events, s.staff, s.resources, s.window)
    new = found[~found["key"].isin(set(base["key"])) & (found["severity"] == "conflict")]
    assert sorted(new["rule_id"]) == ["horse_unavailable", "on_time_off"]


def test_the_world_has_its_own_rule_results_and_they_give_a_full_runs_answer(seeded, monkeypatch):
    """Made with the seed, from the world's files (the committed rule_results.json is never copied), with seasons
    judged on the template days as sample mode judges them. Read back in a fresh process, they answer as every
    check over the whole schedule does, with nothing worked out again."""
    from roundup import catalog
    assert (seeded.folder / rulecache.RESULTS_FILE).exists()
    rulecache.clear()  # as in a process that just started: only the file
    assert rulecache.load(seeded.folder) > 0
    s = seeded.snap
    plans = planning.Plans.from_store(Store.open("sample", seed=seeded.seed))
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)

    def full_run(*args, plans=None):
        with monkeypatch.context() as mp:
            mp.setattr(rulecache, "ENABLED", False)
            return rules.run_all_checks(*args, plans=plans, today=FAR)

    for p in (None, plans, plans.published_only()):
        with rules.judging_seasons_by(sampleshift.seasons("sample")):  # as every sample page judges them
            if p is None:
                args = (s.events, s.staff, s.resources, s.window)
                with catalog.using({}):  # as the first page and rulecache.save run it
                    got, want = rules.run_all_checks(*args, today=FAR), full_run(*args)
            else:
                merged = planning.merge(s.events, p, s.staff)
                args = (merged, s.staff, planning.resources_with(s.resources, merged, p), s.window)
                got, want = rules.run_all_checks(*args, plans=p, today=FAR), full_run(*args, plans=p)
        pd.testing.assert_frame_equal(got, want, check_exact=True)
    assert rulecache.STATS["worked_out"] == 0 and rulecache.STATS["whole_runs"] == 0, rulecache.STATS
    assert rulecache.STATS["fallbacks"] == 0 and rulecache.STATS["reused"] > 0


def test_a_failure_saving_the_worlds_rule_results_never_stops_the_seed(seeded, monkeypatch, tmp_path):
    copy = tmp_path / "copy"
    for src in seeded.folder.rglob("*"):
        if src.is_file() and not src.name.startswith("store_seed") and src.name != rulecache.RESULTS_FILE:
            (copy / src.relative_to(seeded.folder)).parent.mkdir(parents=True, exist_ok=True)
            (copy / src.relative_to(seeded.folder)).write_bytes(src.read_bytes())
    monkeypatch.setattr(sampleshift, "folder", lambda today=None, root=None: copy)

    def broken(*a, **k):
        raise OSError("invented failure: the disk is full")

    monkeypatch.setattr(rulecache, "save", broken)
    seed = sampleshift.seed_file(FAR)
    assert seed == copy / seeded.seed.name and seed.read_bytes() == seeded.seed.read_bytes()
    assert not (copy / rulecache.RESULTS_FILE).exists()  # the rules are then simply worked out


def test_a_world_is_built_once_a_day_and_reused(seeded, monkeypatch):
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    with monkeypatch.context() as mp:
        mp.setattr(sampleshift, "_build", lambda *a: pytest.fail("built the world again"))
        assert sampleshift.folder(FAR, root=seeded.root) == seeded.folder
        assert sampleshift.seed_file(FAR, root=seeded.root) == seeded.seed
    assert not [p for p in seeded.folder.parent.iterdir() if ".tmp" in p.name]
    assert not [p for p in seeded.folder.iterdir() if p.name.endswith(".tmp")]
    # The next day is a world of its own, as of its own midnight, with the same bookings: the week's.
    thursday = FAR + timedelta(days=1)
    nxt = sampleshift.folder(thursday, root=seeded.root)
    assert nxt != seeded.folder and nxt.name == f"{seeded.folder.name[:-8]}{thursday:%Y%m%d}"
    assert _stamp(nxt)["refreshed_at"] == sampleshift.as_of_today(thursday) != _stamp(seeded.folder)["refreshed_at"]
    for name in ("outlook_events.csv", C.SKI_SCHEDULE_FILE, "lodge.csv", C.EQUESTRIAN_SCHEDULE_FILE):
        assert (nxt / name).read_bytes() == (seeded.folder / name).read_bytes(), name
    for name in ("salesforce/offerings.json", "salesforce/volunteer_occurrences.json"):
        records = [json.loads((f / name).read_text(encoding="utf-8"))["records"] for f in (nxt, seeded.folder)]
        assert records[0] == records[1], name
    # New code makes a new seed (and rule results) in the same world: its dates and ids don't change.
    monkeypatch.setattr(sampleshift, "_seed_name", lambda: "store_seed-newcode0.json")
    monkeypatch.setattr(sampleshift, "_save_rule_results", lambda *a: None)
    newer = sampleshift.seed_file(FAR, root=seeded.root)
    try:
        assert newer == seeded.folder / "store_seed-newcode0.json" and newer.read_bytes() == seeded.seed.read_bytes()
    finally:
        newer.unlink()


def test_copies_older_than_eight_days_are_tidied_away(tmp_path):
    now = datetime.combine(MAR10, time(9)).timestamp()
    base = tmp_path / sampleshift.COPIES
    ages = {"old-20270222": 9, "half-built-20270222.tmp-1-2": 20, "recent-20270301": 1, "new-20270308": 30}
    for name, days in ages.items():
        (base / name).mkdir(parents=True)
        os.utime(base / name, (now - days * 86400, now - days * 86400))
    sampleshift._tidy(base, keep=base / "new-20270308", now=now)
    assert sorted(p.name for p in base.iterdir()) == ["new-20270308", "recent-20270301"]


def test_sample_mode_reads_the_world_everywhere(seeded, monkeypatch):
    monkeypatch.setattr(sampleshift, "folder", lambda today=None, root=None: seeded.folder)
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_today", lambda: FAR)
    assert data.load_snapshot("sample").folder == seeded.folder
    reader, _ = sf_settings.get_reader("sample", seeded.folder)
    assert reader.folder == seeded.folder / "salesforce"
    days = {_day(r["Start_Date__c"]) for r in reader.offerings()}
    assert min(days) == date.fromisoformat(seeded.snap.window[0])
    # Past group bookings follow today by whole weeks.
    history, committed = data.load_group_history("sample"), metabase.load_group_history(C.SAMPLE_DIR)
    assert len(history) == len(committed) > 0
    moved = 7 * sampleshift.weeks_ahead(FAR)
    assert [_day(d) for d in history["date"]] == [_day(d) + timedelta(days=moved) for d in committed["date"]]
    assert sampleshift.seed_file(FAR) == seeded.seed  # Store.open("sample")'s default seed
    # Salesforce sample records asked for in real mode stay the committed ones.
    monkeypatch.setattr(C, "SF_MODE", "sample")
    assert sf_settings.get_reader("real", C.RAW_DIR)[0].folder == C.SF_SAMPLE_DIR


def test_without_the_setting_it_is_the_committed_sample(worlds, monkeypatch, tmp_path):
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", False)
    assert sampleshift.folder(FAR, root=tmp_path) == C.SAMPLE_DIR
    assert sampleshift.seed_file(FAR, root=tmp_path) == C.SAMPLE_DIR / store.SEED_FILE
    assert not (tmp_path / sampleshift.COPIES).exists()
    # With it on, the anchor's own week is a world too: the same ids every week.
    assert worlds(ANCHOR_WEEK).folder.parent.name == sampleshift.COPIES


def test_where_no_world_can_be_written_it_is_the_committed_sample(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)

    def full(out, today):
        (out / "half.csv").write_text("date\n", encoding="utf-8")
        raise OSError("invented failure: the disk is full")

    monkeypatch.setattr(sampleshift, "_write_world", full)
    assert sampleshift.folder(FAR, root=tmp_path) == C.SAMPLE_DIR
    assert sampleshift.seed_file(FAR, root=tmp_path) == C.SAMPLE_DIR / store.SEED_FILE
    assert list((tmp_path / sampleshift.COPIES).iterdir()) == []  # nothing half-built is left


def test_the_snapshot_stamp_changes_each_day(monkeypatch):
    # The sample is as of midnight today, following today or not: pages that cache by the stamp alone must not keep
    # yesterday's copy on a server that runs across midnight. Within a day it stays the same.
    monkeypatch.setattr(C, "SF_MODE", "")

    def stamp(follows: bool, when: datetime) -> float:
        monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", follows)
        monkeypatch.setattr(data, "mountain_now", lambda: when)
        monkeypatch.setattr(data, "mountain_today", lambda: when.date())
        return data.snapshot_stamp("sample")

    for follows in (True, False):
        # A Sunday, the Monday after it, then a Tuesday and a Wednesday: four days, four stamps.
        days = [stamp(follows, datetime(2026, 12, d, 9, 0)) for d in (20, 21, 22, 23)]
        assert len(set(days)) == 4, follows
        assert stamp(follows, datetime(2026, 12, 22, 0, 1)) == stamp(follows, datetime(2026, 12, 22, 23, 59))


def test_the_default_week_builds_exactly_the_committed_seed(sample_snapshot):
    s = sample_snapshot
    built = sample_store.build_seed(s.events, s.staff, s.window)
    committed = json.loads((C.SAMPLE_DIR / store.SEED_FILE).read_text(encoding="utf-8"))
    assert json.loads(json.dumps(built, default=str)) == committed


def test_school_and_ski_rows_keep_their_ids_in_every_world(worlds):
    """Their ids hash their own dates and what they are, never where a row sits in the file."""
    a, b = worlds(DEC18), worlds(DEC25)
    lo, hi = pd.Timestamp(b.snap.window[0]), pd.Timestamp(a.snap.window[1])
    for source in ("school_district", "ski_schedule", "equestrian_schedule"):
        ids = [set(w.snap.events.loc[(w.snap.events["source"] == source) & (w.snap.events["start"] >= lo)
                                     & (w.snap.events["start"] < hi), "event_id"]) for w in (a, b)]
        assert ids[0] and ids[0] == ids[1], source


# ---------------------------------------------------------------------------
# Seasons follow the template: the moving sample is the winter it was made as, whatever the real date
# ---------------------------------------------------------------------------
JUL14 = date(2027, 7, 14)  # a summer Wednesday, months past the ski season: its week copies template B (Dec 14-20)


def _hits(snap, fn, plans=None) -> pd.DataFrame:
    with rules.judging_seasons_by(fn):
        return rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window, plans=plans)


def test_each_real_day_has_a_template_day_on_its_own_weekday():
    d = date(2025, 11, 3)
    while d <= date(2028, 3, 5):
        t = sampleshift.template_day(d)
        assert date(2026, 12, 7) <= t <= date(2026, 12, 20) and t.weekday() == d.weekday(), d
        assert sampleshift.week_index(t) == sampleshift.week_index(d) % 2, d  # the template its week copies
        d += timedelta(days=1)
    for t in (date(2026, 12, 7) + timedelta(days=i) for i in range(14)):
        assert sampleshift.template_day(t) == t
    assert sampleshift.template_day(JUL14) == date(2026, 12, 16)
    assert sampleshift.template_day(pd.Timestamp("2027-07-14 09:30")) == pd.Timestamp("2026-12-16 09:30")


def test_only_the_sample_following_today_is_judged_on_its_template_days(monkeypatch):
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    assert sampleshift.seasons("sample") is sampleshift.template_day
    assert sampleshift.seasons("real") is None
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", False)
    assert sampleshift.seasons("sample") is None
    with rules.judging_seasons_by(sampleshift.template_day):
        assert rules.season_for(JUL14) == "Winter" and rules.in_ski_season(JUL14)
        assert rules.max_programs_per_block(JUL14) == C.MAX_PROGRAMS_PER_BLOCK["Winter"]
        assert rules.seasons_key() == "roundup.sampleshift.template_day"
        with rules.judging_seasons_by(None):  # nested: the outer one is back on the way out
            assert rules.season_for(JUL14) == "Summer"
        assert rules.season_for(JUL14) == "Winter"
    assert rules.season_for(JUL14) == "Summer" and not rules.in_ski_season(JUL14) and rules.seasons_key() == ""
    assert rules.max_programs_per_block(JUL14) == C.MAX_PROGRAMS_PER_BLOCK["Summer"]


def test_a_world_in_july_is_judged_as_the_winter_it_was_made_as(worlds):
    """With the window pinned at Jul 14, 2027, no sample ski lesson is "outside ski season" and the time blocks keep
    Winter's limit: the same hits, rule for rule, as the December world whose weeks take turns the same way (A, B, A,
    B, A). On the real date, as before, every ski lesson was a conflict and no block was full."""
    july, december = worlds(JUL14), worlds(DEC18)
    assert [k % 2 for k in sampleshift.window(JUL14)] == [k % 2 for k in sampleshift.window(DEC18)]
    lessons = july.snap.events[july.snap.events["program_code"] == "SKI"]
    assert len(lessons) > 100
    found = _hits(july.snap, sampleshift.template_day)
    assert not found["message"].str.contains("outside ski season").any()
    capped = found[found["rule_id"] == "block_capacity"]
    assert len(capped) and capped["message"].str.contains(
        f"the Winter limit is {C.MAX_PROGRAMS_PER_BLOCK['Winter']}.", regex=False).all()
    assert found["rule_id"].value_counts().to_dict() == _hits(december.snap, None)["rule_id"].value_counts().to_dict()
    old = _hits(july.snap, None)
    assert old["message"].str.contains("outside ski season").sum() > 100
    assert not (old["rule_id"] == "block_capacity").any()


def test_real_data_is_still_judged_on_the_real_date(monkeypatch):
    """An event on Jul 14 is judged as Summer in real mode, whatever the sample does: a ski lesson that day is outside
    ski season, and three programs in one time block are within Summer's limit. The moving sample's would be a
    winter's."""
    from tests.conftest import ev, events, person, resources_df, staff_df
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    day = JUL14.isoformat()
    rows = events(ev("SKI - Lesson", start=f"{day} 09:00", end=f"{day} 11:30", department="Ski & Snowboard",
                     location="McGrath Mountain Center"),
                  *(ev(f"{code} - Sample Group {code}", start=f"{day} 12:45", end=f"{day} 14:00")
                    for code in ("AR", "CY", "IC")))
    snap = SimpleNamespace(events=rows, staff=staff_df(person("pat")), resources=resources_df(), window=None)
    real = _hits(snap, sampleshift.seasons("real"))
    assert real["message"].str.contains("SKI - Lesson.* is outside ski season").any()
    assert not (real["rule_id"] == "block_capacity").any()
    sample = _hits(snap, sampleshift.seasons("sample"))
    assert not sample["message"].str.contains("outside ski season").any()
    assert sample.loc[sample["rule_id"] == "block_capacity", "message"].tolist() == [
        "3 programs in the 12:45–2:00 PM block on Wed Jul 14; the Winter limit is 2."]


def test_the_same_rows_give_the_same_hits_whichever_way_the_cache_was_filled_first(worlds, monkeypatch):
    """Hits worked out on the real date are never reused for the template days, nor the other way round
    (rules.seasons_key is in every kept part's key)."""
    s = worlds(JUL14).snap

    def full(fn):
        with monkeypatch.context() as mp:
            mp.setattr(rulecache, "ENABLED", False)
            return _hits(s, fn)

    ways = (None, sampleshift.template_day)
    want = {fn: full(fn) for fn in ways}
    assert len(want[None]) != len(want[sampleshift.template_day])  # the two ways differ, so this says something
    for order in (ways, ways[::-1]):
        rulecache.clear()
        for fn in order * 2:  # worked out, then kept
            pd.testing.assert_frame_equal(_hits(s, fn), want[fn], check_exact=True)
        assert rulecache.STATS["reused"] > 0


def test_the_seeds_words_go_by_the_real_calendar_whatever_judges_the_seasons(worlds, monkeypatch):
    """The seed's availability requests are named from their first day, a real date, as their months are: Aug 9,
    2027 is summer, even when the run that builds the seed judges seasons on the template days."""
    w = worlds(JUL14)
    monkeypatch.setattr(sampleshift, "_save_rule_results", lambda *a: None)  # only the seed, here
    monkeypatch.setattr(sampleshift, "_seed_name", lambda: "store_seed-seasons0.json")  # this test's own
    try:
        with rules.judging_seasons_by(sampleshift.template_day):
            seed = _seed(JUL14, w.root, monkeypatch)
        titles = [r["title"] for r in json.loads(seed.read_text(encoding="utf-8"))["availability_requests"]]
        assert titles[0] == "Summer session availability" and "August volunteer availability" in titles
    finally:
        (w.folder / "store_seed-seasons0.json").unlink(missing_ok=True)


def test_the_worlds_rule_results_are_saved_judged_on_the_template_days(seeded, monkeypatch):
    """So the first page reads them (pages judge the moving sample on its template days): judged on the real date
    instead, none of them would be used."""
    s = seeded.snap
    for fn, used in ((sampleshift.template_day, True), (None, False)):
        rulecache.clear()
        rulecache.load(seeded.folder)
        with catalog.using({}):
            _hits(s, fn)
        assert (rulecache.STATS["worked_out"] + rulecache.STATS["whole_runs"] == 0) is used, (fn, rulecache.STATS)


@pytest.fixture
def july(worlds, monkeypatch, tmp_path):
    """Sample mode on Jul 14, 2027, 7:00 AM, reading that day's world (built under a temporary folder)."""
    w = worlds(JUL14)
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(sampleshift, "folder", lambda today=None, root=None: w.folder)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(JUL14, time(7)))
    monkeypatch.setattr(data, "mountain_today", lambda: JUL14)
    return w


def test_the_shared_loads_judge_the_moving_sample_on_its_template_days(july):
    """ui._load and ui._with_plans are shared by every session: they judge the seasons as the mode does, whatever the
    run that fills them. Real mode keeps the real date (sampleshift.seasons)."""
    from roundup import ui
    plans = planning.Plans.from_store(Store.open("sample", seed=C.SAMPLE_DIR / store.SEED_FILE))
    ui._load.clear()
    ui._with_plans.clear()
    try:
        with rules.judging_seasons_by(None):
            snap, found, _ = ui._load("sample", -7.0, JUL14.isoformat())
            _, planned, _ = ui._with_plans("sample", -7.0, "seasons-test", plans, JUL14.isoformat())
    finally:
        ui._load.clear()
        ui._with_plans.clear()
    assert snap.folder == july.folder
    for hits in (found, planned):
        assert not hits["message"].str.contains("outside ski season").any()
        assert hits["message"].str.contains("the Winter limit is").any()


def test_a_pop_ups_own_run_judges_the_seasons_as_its_page_did(monkeypatch):
    """ui.fresh, which every pop-up starts with: a fragment's run doesn't go through ui.context."""
    from roundup import ui
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    for mode, fn in (("sample", sampleshift.template_day), ("real", None)):
        ctx = SimpleNamespace(snap=SimpleNamespace(mode=mode), store=None, version=-1)
        with rules.judging_seasons_by(sampleshift.template_day if fn is None else None):
            assert ui.fresh(ctx) is ctx
            assert rules.SEASON_DAY.get() is fn


def test_a_pages_own_rules_judge_the_moving_sample_on_its_template_days(july, monkeypatch):
    """Booking's Find a time works out the rules itself (rules.find_availability, cached): in July, the sample's ski
    lessons can still be booked, as in December; Challenge Course still runs in Spring, Summer and Fall only."""
    from tests.test_pages import errors, run_page
    at = run_page(monkeypatch, "availability", "Group reservations")
    at.session_state["booking_tab"] = "Find a time"
    at.session_state["avail_prog"] = "SKI"
    at.run()
    assert errors(at) == []
    said = " ".join(str(i.value) for i in at.info)
    assert "ski season only" not in said and any("Qualified staff free" in d.value.columns for d in at.dataframe)
    at.session_state["avail_prog"] = "CC"
    at.run()
    assert errors(at) == []
    said = " ".join(str(i.value).replace("\u00a0", " ") for i in at.info)
    assert "Challenge Course runs in Spring, Summer and Fall only." in said


def test_the_ski_season_tab_shows_the_samples_own_weeks_once_they_leave_the_season(july, monkeypatch):
    """Instead of the real season's empty weeks (Nov 23, 2026 to Apr 12, 2027, every one blank in July), the
    weeks the world covers, and that the sample is a winter that repeats."""
    from tests.test_pages import errors, run_page
    at = run_page(monkeypatch, "programs", "Program manager", {"cal": "ski", "day": JUL14.isoformat(), "tab": "season"})
    assert errors(at) == []
    season = next(t for t in at.tabs if t.label == "Season")
    words = " ".join(c.value for c in season.caption)
    assert "The sample data is a winter that repeats" in words
    stats = " ".join(m.value for m in season.markdown if "rb-stats" in m.value)
    assert "Jul 5, 2027 – Aug 8, 2027" in stats and "week 2 of 5" in stats
    table = next(d.value for d in season.dataframe if "Week of" in d.value.columns)
    assert [pd.Timestamp(w).date() for w in table["Week of"]] == [date(2027, 7, 5) + timedelta(weeks=i)
                                                                   for i in range(5)]
    assert table["Booked in Salesforce"].sum() > 0 and table["When"].tolist()[:2] == ["Past", "This week"]


def test_in_december_the_ski_season_tab_is_the_real_season_as_before(worlds, monkeypatch, tmp_path):
    """Today (Tue Dec 22, 2026) the world's weeks are all in the real season: the tab is as it was, every week of
    the season and nothing said about the sample."""
    from tests.test_pages import errors, run_page
    today = date(2026, 12, 22)
    w = worlds(today)
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(sampleshift, "folder", lambda today=None, root=None: w.folder)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(today, time(7)))
    monkeypatch.setattr(data, "mountain_today", lambda: today)
    at = run_page(monkeypatch, "programs", "Program manager", {"cal": "ski", "day": today.isoformat(), "tab": "season"})
    assert errors(at) == []
    season = next(t for t in at.tabs if t.label == "Season")
    assert "winter that repeats" not in " ".join(c.value for c in season.caption)
    stats = " ".join(m.value for m in season.markdown if "rb-stats" in m.value)
    assert "Nov 25, 2026 – Apr 15, 2027" in stats and "week 5 of 21" in stats
    table = next(d.value for d in season.dataframe if "Week of" in d.value.columns)
    assert pd.Timestamp(table["Week of"].iloc[0]).date() == date(2026, 11, 23) and len(table) == 21


def test_the_committed_sample_gets_the_same_hits_judged_either_way(sample_snapshot):
    """Its template weeks are their own template days and its other weeks are winter too (data/sample is what sample
    mode reads where no world can be written): nothing changes on its own dates, nor in December's worlds."""
    s = sample_snapshot
    plans = planning.Plans.from_store(Store.open("sample", seed=C.SAMPLE_DIR / store.SEED_FILE))
    merged = planning.merge(s.events, plans, s.staff)
    for args, p in (((s.events, s.staff, s.resources, s.window), None),
                    ((merged, s.staff, planning.resources_with(s.resources, merged, plans), s.window), plans)):
        with rules.judging_seasons_by(None):
            want = rules.run_all_checks(*args, plans=p)
        with rules.judging_seasons_by(sampleshift.template_day):
            got = rules.run_all_checks(*args, plans=p)
        pd.testing.assert_frame_equal(got, want, check_exact=True)
