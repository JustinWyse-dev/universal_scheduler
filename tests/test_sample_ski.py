"""The sample's ski plants (roundup/sample_data.py's _SkiPlanter, roundup/sample_store.py's _seed_ski): every ski
audit issue, the call-out, lesson coverage, check-offs and the preference cases, in both template weeks (A, Mon
Dec 7 to Sun Dec 13, 2026, and B, the week after), each found in the files themselves by its keys, statuses, fills
and times, never through the audit. The sample is generated once into a temporary folder; the committed one is
never changed. Invented data only."""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, sample_data, sample_store, skischema
from roundup.exports.common import SF_ID
from roundup.sample_data import (DECLINED_OFFER, SKI_CHECKOFF_LABELS, SKI_CHECKOFFS, SKI_EQUIPMENT, SKI_NEW_HIRES,
                                 SKI_SEED, SKI_UNMAPPED)
from roundup.sources import ski
from roundup.sources.common import staff_id_for

ANCHOR = C.SAMPLE_ANCHOR_DATE  # Mon Dec 7, 2026: template A's Monday; template B's is a week later
WEEKS = (0, 1)
TUE, WED, THU, FRI, SAT, SUN = range(1, 7)
LABEL_OF = {label: term for term, label in SKI_CHECKOFF_LABELS.items()}


def _day(week: int, weekday: int) -> str:
    return (ANCHOR + timedelta(days=7 * week + weekday)).isoformat()


def _days(week: int) -> set[str]:
    return {_day(week, i) for i in range(7)}


@pytest.fixture(scope="module")
def s(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ski_sample")
    counts = sample_data.generate(ANCHOR, C.SAMPLE_SEED, folder=folder)

    def csv(name: str) -> pd.DataFrame:
        return pd.read_csv(folder / name, dtype=str, keep_default_na=False)

    body = json.loads((folder / "salesforce" / "ski_bookings.json").read_text(encoding="utf-8"))
    books = pd.DataFrame([{**{c: r.get(c, "") for c in skischema.BOOKING_COLUMNS if c != "record_id"},
                           "record_id": r["Id"]} for r in body["records"]])
    sheet = csv(C.SKI_SCHEDULE_FILE)
    checkoffs = csv(C.SKI_CHECKOFFS_FILE)
    return SimpleNamespace(folder=folder, counts=counts, sheet=sheet, body=body, books=books, checkoffs=checkoffs,
                           coverage=csv(C.SKI_COVERAGE_FILE), offerings=csv("portal_offerings.csv"),
                           outlook=csv("outlook_events.csv"),
                           checked={sid: {LABEL_OF[x] for x in g["checkoff"]}
                                    for sid, g in checkoffs.groupby("staff_id")})


@pytest.fixture(scope="module")
def snap(s):
    return data.load_snapshot("sample", folder=s.folder)


# ---------------------------------------------------------------------------
# Small readers
# ---------------------------------------------------------------------------
def _lessons(s, day: str | None = None, half: str | None = None) -> pd.DataFrame:
    x = s.sheet[s.sheet["kind"] == "lesson"]
    if day is not None:
        x = x[x["date"] == day]
    if half is not None:
        x = x[x["half"] == half]
    return x


def _grid(rows: pd.DataFrame) -> pd.DataFrame:
    """On the grid: not below it and not cancelled."""
    return rows[(rows["below_grid"] != "1") & (rows["status"] != "cancelled")]


def _bookings_of(s, row) -> pd.DataFrame:
    return s.books[(s.books["pkey"] == row["pkey"]) & (s.books["date"] == row["date"])]


def _only_bookings(s) -> pd.DataFrame:
    """Bookings with no lesson on the sheet that day under their key."""
    keys = set(zip(_lessons(s)["pkey"], _lessons(s)["date"]))
    return s.books[[(k, d) not in keys for k, d in zip(s.books["pkey"], s.books["date"])]]


def _on_grid_people(s, day: str) -> set[str]:
    rows = s.sheet[(s.sheet["date"] == day) & s.sheet["kind"].isin(["shift", "flex"])]
    return set(rows["instructor"])


def _busy(s, day: str, half: str) -> set[str]:
    rows = s.sheet[(s.sheet["date"] == day) & s.sheet["kind"].isin(["lesson", "program"])
                   & (s.sheet["half"] == half) & (s.sheet["status"] != "cancelled") & (s.sheet["below_grid"] != "1")]
    return set(rows["instructor"]) - {""}


def _week_counts(s, week: int) -> dict[str, tuple[int, int]]:
    """Instructor -> (equipment lessons, lessons) on the grid that week."""
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    rows = _grid(_lessons(s))
    for r in rows[rows["date"].isin(_days(week)) & (rows["instructor"] != "")].to_dict("records"):
        out[r["instructor"]][0] += r["lesson_type"] == "Equipment"
        out[r["instructor"]][1] += 1
    return {k: tuple(v) for k, v in out.items()}


# ---------------------------------------------------------------------------
# The sheet
# ---------------------------------------------------------------------------
def test_the_sheet_has_the_new_columns_and_fourteen_days(s):
    assert list(s.sheet.columns) == list(skischema.SHEET_COLUMNS)
    days = sorted(set(s.sheet["date"]))
    assert days == sorted(_days(0) | _days(1)) and s.counts[C.SKI_SCHEDULE_FILE] == len(s.sheet)
    assert all(t == f"{date.fromisoformat(d):%a} {d}" for d, t in zip(s.sheet["date"], s.sheet["tab"]))
    lessons = _grid(_lessons(s))
    assert set(lessons["section"]) == {"Equipment", "Priority Booking", "Single", "Session"}
    # Each section's lessons start together under its heading, by half day.
    starts = lessons.groupby(["date", "half", "section"])["start"].nunique()
    assert (starts == 1).all()
    assert set(zip(lessons["half"], lessons["section"], lessons["start"])) <= {
        (half, section, start) for half, by in sample_data.SKI_STARTS.items() for section, start in by.items()}
    assert set(lessons["lesson_type"]) == {"Ski", "Snowboard", "Equipment", "Session"}
    assert ((lessons["lesson_type"] == "Equipment") == lessons["discipline"].isin(SKI_EQUIPMENT)).all()
    # Initials only: the title's and the initials column agree, and each key names one participant or a group.
    assert all(t.endswith(" · " + i) for t, i in zip(lessons["title"], lessons["initials"]))
    assert all(re.fullmatch(r"s-\d{4}(\+s-\d{4})*", k) for k in _lessons(s)["pkey"])


@pytest.mark.parametrize("week", WEEKS)
def test_resorts_disciplines_hoc_and_rows_below_the_grid(s, week):
    rows = _lessons(s)[_lessons(s)["date"].isin(_days(week))]
    assert set(rows["resort"]) == {"", "DV", "CY", "PCM"}
    assert all(r == "" or n.endswith(f"At {C.SKI_RESORTS[r]}") for r, n in zip(rows["resort"], rows["notes"]))
    # Generic discipline terms, one of them on purpose with no check-off mapped to it.
    assert set(rows["discipline"]) <= set(SKI_CHECKOFF_LABELS) and SKI_UNMAPPED in set(rows["discipline"])
    # HandsOn Connect: only that a cell had a number ("1"), never the number.
    assert set(s.sheet["hoc"]) == {"", "1"} and "1" in set(rows["hoc"])
    # Rows below the grid, under a cancelled heading: no section, cancelled, one with no instructor.
    below = rows[rows["below_grid"] == "1"]
    assert len(below) >= 2 and set(below["status"]) == {"cancelled"} and set(below["section"]) == {""}
    assert (below["instructor"] == "").any() and (below["instructor"] != "").any()


@pytest.mark.parametrize("week", WEEKS)
def test_flex_on_call_and_off_rows_on_weekdays(s, week):
    days = s.sheet[s.sheet["date"].isin({_day(week, i) for i in range(5)})]
    flex = days[days["kind"] == "flex"]
    assert {(t, n) for t, n in zip(flex["title"], flex["notes"])} == {("Flex (on call)", ski.ON_CALL_NOTE),
                                                                     ("Flex", ski.FLEX_NOTE)}
    # The one flexing on a weekday also teaches then; every weekday has instructors OFF.
    flexing = flex.loc[flex["title"] == "Flex", "instructor"].iloc[0]
    assert (_lessons(s, flex.loc[flex["title"] == "Flex", "date"].iloc[0])["instructor"] == flexing).any()
    assert all((days[(days["date"] == d) & (days["kind"] == "off")]).shape[0] for d in sorted(set(days["date"])))


@pytest.mark.parametrize("week", WEEKS)
def test_lessons_with_no_instructor_and_a_day_short_only_of_volunteers(s, week):
    rows = _grid(_lessons(s))
    empty = rows[rows["date"].isin(_days(week)) & (rows["instructor"] == "")]
    assert (empty["fill"] == "no_instructor").all() and empty["notes"].str.startswith("NOT STAFFED").all()
    assert len(set(empty["date"])) >= 4 and set(empty["half"]) == {"AM", "PM"}
    tue = empty[empty["date"] == _day(week, TUE)]
    assert sorted(tue["half"]) == ["AM", "AM", "PM"] and list(tue["resort"]).count("DV") == 1  # "AM 2, PM 1 · DV 1"
    assert (empty[empty["date"] == _day(week, THU)]["resort"] == "CY").any()
    # Monday is short only of volunteers: yellow rows and nobody missing.
    mon = rows[rows["date"] == _day(week, 0)]
    assert (mon["fill"] == "needs_volunteer").sum() == 2 and (mon["instructor"] != "").all()


def test_one_volunteer_has_nothing_in_the_second_week(s):
    """The sheet's 14 days put both teams on both weekends; the second week Lark helps both, so Moss (the Howlers'
    volunteer the first week) has nothing that week: a volunteer's empty week for My schedule and Home. The eight
    MORE_VOLUNTEERS help on the weekend Team Flyers rows both weeks."""
    volunteers = {f"{f} {l}" for f, l in zip(sample_data.VOL_FIRST, sample_data.VOL_LAST)} | set(
        sample_data.MORE_VOLUNTEERS)
    assert len(volunteers) == 14

    def helping(week: int) -> set[str]:
        rows = s.sheet[s.sheet["date"].isin(_days(week)) & (s.sheet["status"] != "cancelled")]
        return {v.strip() for cell in rows["volunteers"] for v in cell.split(";") if v.strip()}

    assert helping(0) == volunteers  # all six help the first week
    assert volunteers - helping(1) == {"Moss Icefall"}
    teams = s.sheet[s.sheet["kind"] == "program"]
    for week in WEEKS:
        howlers = teams[teams["date"].isin(_days(week)) & (teams["title"] == "Howlers")]
        assert len(howlers) == 2 and set(howlers["volunteers"]) == {"Moss Icefall" if week == 0 else "Lark Snowfield"}


@pytest.mark.parametrize("week", WEEKS)
def test_the_snapshot_rules_lessons(s, week):
    """For the 48-hour rule: a Deer Valley and a Canyons lesson with an instructor on Tuesday, a Deer Valley one on
    Thursday."""
    rows = _grid(_lessons(s))
    rows = rows[rows["instructor"] != ""]
    tue, thu = rows[rows["date"] == _day(week, TUE)], rows[rows["date"] == _day(week, THU)]
    assert {"DV", "CY"} <= set(tue["resort"]) and "DV" in set(thu["resort"])


# ---------------------------------------------------------------------------
# Salesforce's ski bookings
# ---------------------------------------------------------------------------
def test_the_bookings_are_salesforce_shaped_with_the_sheets_keys(s):
    body = s.body
    refreshed = dict(line.split("=", 1) for line in (s.folder / "refreshed_at.txt").read_text(
        encoding="utf-8").splitlines())["refreshed_at"]
    assert body["as_of"] == refreshed == "2026-12-07T07:00-07:00"
    assert body["fields"] == ["resort", "discipline", "start", "equipment", "participants"]
    assert body["totalSize"] == len(body["records"]) == len(s.books) == s.counts["ski_bookings.json"]
    ids = [r["Id"] for r in body["records"]]
    assert len(set(ids)) == len(ids) and all(SF_ID.match(i) and len(i) == 18 and i.startswith("a0K") for i in ids)
    assert all(r["attributes"]["url"].endswith(f"/{r['Id']}") for r in body["records"])
    assert s.books["booking_key"].is_unique and s.books["booking_key"].str.fullmatch(r"skb-\d{4}").all()
    assert all(set(r) - {"attributes", "Id"} == set(skischema.BOOKING_COLUMNS) - {"record_id"}
               for r in body["records"])
    # The sheet's own participant keys; a booking with no lesson has a key of its own.
    sheet_keys = set(_lessons(s)["pkey"])
    assert set(s.books["pkey"]) - sheet_keys == set(_only_bookings(s)["pkey"])
    # Every status in skischema's tables, Alternative Lesson and a cancellation among them.
    statuses = set(skischema.BELONG_STATUSES) | set(skischema.NOT_BELONG_STATUSES) | {
        skischema.ALTERNATIVE_STATUS, "Cancelled"}
    assert set(s.books["status"]) == statuses and DECLINED_OFFER in statuses
    assert (s.books["status"] == "Registered").mean() > 0.6
    # Groups with and without participant rows; one person is "" (no count).
    groups = s.books[s.books["group"] == "1"]
    assert {"0", "2"} <= set(groups["participants"]) and set(s.books.loc[s.books["group"] == "", "participants"]) == {""}
    assert all(datetime.fromisoformat(c) < datetime.fromisoformat(d + "T23:59") for c, d in
               zip(s.books["created"], s.books["date"]))


@pytest.mark.parametrize("week", WEEKS)
def test_every_audit_issue_is_planted(s, week):
    lessons = _lessons(s)
    lessons = lessons[lessons["date"].isin(_days(week))]
    grid = _grid(lessons)
    only = _only_bookings(s)
    only = only[only["date"].isin(_days(week))]

    def booked(row) -> list[dict]:
        return _bookings_of(s, row).to_dict("records")

    def one(rows: pd.DataFrame, what: str) -> dict:
        assert len(rows), what
        return rows.iloc[0].to_dict()

    # AUD-01: a booking with no row (one at Deer Valley), and one whose row is below the grid.
    belonging = only[only["status"].isin(skischema.BELONG_STATUSES)]
    assert len(belonging) >= 2 and "DV" in set(belonging["resort"])
    below = lessons[lessons["below_grid"] == "1"]
    assert any(b["status"] == "Registered" for _, r in below.iterrows() for b in booked(r))
    # AUD-02: on the grid with its booking cancelled; on the grid with none; below it and cancelled too (nothing).
    assert any(b["status"] == "Cancelled" for _, r in grid.iterrows() for b in booked(r))
    assert any(not booked(r) for _, r in grid.iterrows())
    assert any(booked(r) and all(b["status"] == "Cancelled" for b in booked(r)) for _, r in below.iterrows())
    # AUD-03 and AUD-04: pink rows (offered): Waitlist Registered now; still Waitlist Scheduled; a declined offer.
    offered = {b["status"] for _, r in grid[grid["fill"] == "offered"].iterrows() for b in booked(r)}
    assert {"Waitlist Registered", "Waitlist Scheduled", DECLINED_OFFER} <= offered
    # AUD-05: another start that half day, another half day, two bookings for one row, and the same initials
    # under another key ("Possible match: check.").
    pairs = [(r, b) for _, r in grid.iterrows() for b in booked(r)]
    assert any(r["half"] == b["half"] and r["start"] != b["start"] for r, b in pairs)
    assert any(r["half"] != b["half"] for r, b in pairs)
    assert any(len(booked(r)) == 2 for _, r in grid.iterrows())
    near = [r for _, r in grid.iterrows() if not booked(r) and r["instructor"]
            and ((only["date"] == r["date"]) & (only["half"] == r["half"]) & (only["initials"] == r["initials"])
                 & only["status"].isin(skischema.BELONG_STATUSES)).any()]
    assert near
    # AUD-06: Deer Valley on the sheet, Canyons in Salesforce.
    assert any(r["resort"] == "DV" and b["resort"] == "CY" for r, b in pairs)
    # AUD-07: an equipment lesson that isn't one in Salesforce, and another discipline there.
    assert any(r["lesson_type"] == "Equipment" and b["equipment"] == "0" for r, b in pairs)
    assert any(r["discipline"] != b["discipline"] for r, b in pairs)
    # AUD-08: a lesson whose instructor isn't checked off for it (with its volunteers: Ready), and the unmapped one.
    unchecked = [r for _, r in grid.iterrows() if r["instructor"] and r["discipline"] != SKI_UNMAPPED
                 and r["discipline"] not in s.checked.get(staff_id_for(r["instructor"]), set())]
    assert any(r["volunteers"] for r in unchecked)
    assert (grid["discipline"] == SKI_UNMAPPED).any()
    # AUD-09: off that day's grid; on approved time off (no sub) while on the sheet; two lessons in one morning;
    # approved for a sub while the sheet still has them.
    taught = grid[(grid["instructor"] != "")]
    assert any(name not in _on_grid_people(s, d) for name, d in zip(taught["instructor"], taught["date"])
               if name in {n for n in SKI_CHECKOFFS})
    approved = s.coverage[(s.coverage["state"] == "approved") & s.coverage["day"].isin(_days(week))]
    still = [(c["sub_staff_id"], c) for c in approved.to_dict("records")
             if ((taught["date"] == c["day"]) & (taught["half"] == c["half"])
                 & (taught["instructor"].map(staff_id_for) == c["staff_id"])).any()]
    assert {bool(sub) for sub, _ in still} == {True, False}
    twice = taught[taught["half"] == "AM"].groupby(["date", "instructor"]).size()
    assert (twice >= 2).any()
    # AUD-11: a group with no participant rows in Salesforce (test_both_groups_have_their_counts: one with them).
    assert any(b["group"] == "1" and b["participants"] == "0" for r, b in pairs)


def test_both_groups_have_their_counts(s):
    """K.M. & T.R. have their two participant rows in both weeks; the planted group on Friday has none."""
    groups = s.books[s.books["group"] == "1"]
    for week in WEEKS:
        mine = groups[groups["date"].isin(_days(week))]
        assert sorted(mine["participants"]) == ["0", "2"], week
        assert mine.loc[mine["participants"] == "0", "initials"].tolist() == [""]
        assert (mine["date"] == _day(week, FRI)).all()


# ---------------------------------------------------------------------------
# The call-out, check-offs, coverage and preferences
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("week", WEEKS)
def test_the_call_out_has_someone_for_each_list(s, week):
    plant = SKI_SEED["callout"]
    day, half = _day(week, plant["weekday"]), plant["half"]
    lesson = _grid(_lessons(s, day, half))
    lesson = lesson[lesson["instructor"].map(staff_id_for) == plant["instructor"]]
    assert len(lesson) == 1
    term = lesson.iloc[0]["discipline"]
    grid, busy = _on_grid_people(s, day), _busy(s, day, half)
    supervisor = s.sheet[(s.sheet["date"] == day) & (s.sheet["title"] == "Supervisor")]["instructor"].iloc[0]
    off = set(s.sheet[(s.sheet["date"] == day) & (s.sheet["kind"] == "off")]["instructor"])
    checked = {name for name in SKI_CHECKOFFS if term in s.checked.get(staff_id_for(name), set())}
    free = {p for p in grid if p not in busy and p != supervisor} & checked
    lessons = _grid(_lessons(s, day))

    def resorts(name: str) -> set[str]:
        return set(lessons.loc[lessons["instructor"] == name, "resort"])

    assert {p for p in free if resorts(p) <= {""}}, "same resort"
    assert {p for p in free if resorts(p) - {""}}, "resort change"
    called = {p for p in checked - grid - off - busy if not (s.sheet[(s.sheet["date"] == day)]["instructor"] == p).any()}
    assert called, "call list"
    # The supervisor, on the grid and checked off, has another department's booking that day.
    assert supervisor in checked
    other = s.outlook[(s.outlook["start"].str[:10] == day) & (s.outlook["calendar"] == "camps")]
    assert other["attendees"].str.contains(supervisor).any()


def test_check_offs(s, snap):
    assert list(s.checkoffs.columns) == list(skischema.CHECKOFF_COLUMNS)
    assert set(s.checkoffs["checkoff"]) <= set(SKI_CHECKOFF_LABELS.values())
    assert SKI_CHECKOFF_LABELS[SKI_UNMAPPED] in set(s.checkoffs["checkoff"])
    hires = s.checkoffs[s.checkoffs["new_hire"] == "1"]
    assert set(hires["staff_id"]) == {staff_id_for(n) for n in SKI_NEW_HIRES} and len(hires) == 1
    roles = dict(zip(snap.staff["staff_id"], snap.staff["role"]))
    assert "intern" in {roles.get(sid) for sid in s.checkoffs["staff_id"]}
    most = s.checkoffs["staff_id"].value_counts()
    for week in WEEKS:
        counts = _week_counts(s, week)
        top = max(counts, key=lambda p: counts[p][0])
        assert staff_id_for(top) == most.index[0] and most.iloc[0] > most.iloc[1]
        assert all(counts[top][0] > n for p, (n, _) in counts.items() if p != top)
        # Two tied on equipment lessons and apart on lessons (who comes first on a cover list).
        assert any(a[0] == b[0] and a[1] != b[1] for a in counts.values() for b in counts.values())
        # Someone on a no-instructor lesson's day isn't checked off for its discipline.
        empty = _grid(_lessons(s))
        empty = empty[empty["date"].isin(_days(week)) & (empty["instructor"] == "")]
        assert any(term not in s.checked.get(staff_id_for(p), set())
                   for d, term in zip(empty["date"], empty["discipline"]) for p in _on_grid_people(s, d))


@pytest.mark.parametrize("week", WEEKS)
def test_lesson_coverage(s, week):
    cov = s.coverage
    assert list(cov.columns) == list(skischema.COVERAGE_COLUMNS) and "reason" not in cov.columns
    mine = cov[cov["day"].isin(_days(week))]
    assert set(mine["state"]) == {"open", "pending", "approved"}
    ahead = {(date.fromisoformat(d) - date.fromisoformat(r)).days for d, r in zip(mine["day"], mine["requested_on"])}
    assert {10, 20} <= ahead
    assert ((mine["state"] == "approved") & (mine["sub_staff_id"] == "")).any()
    assert (mine.loc[mine["state"] == "pending", "sub_staff_id"] != "").all()  # a sub signed up
    assert (mine.loc[mine["state"] == "open", "sub_staff_id"] == "").all()
    assert "" in set(mine["half"])  # a full day
    for r in mine.to_dict("records"):  # the id the reader gives it
        text = "|".join(r[k] for k in ("staff_id", "day", "half", "requested_on"))
        assert r["request_id"] == "cov-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


@pytest.mark.parametrize("week", WEEKS)
def test_the_preference_cases(s, week):
    rows = _grid(_lessons(s))
    rows = rows[rows["date"].isin(_days(week)) & (rows["instructor"] != "")]
    by_key = rows.groupby("pkey")["instructor"].agg(["size", "nunique"])
    assert ((by_key["size"] == 7) & (by_key["nunique"] == 4)).any()
    assert ((by_key["size"] == 3) & (by_key["nunique"] == 3)).any()
    # Each participant key's lessons stay inside one week.
    weeks = _lessons(s).groupby("pkey")["date"].agg(lambda d: {(date.fromisoformat(x) - ANCHOR).days // 7 for x in d})
    assert (weeks.map(len) == 1).all()
    # One instructor at Deer Valley in the morning and Canyons in the afternoon.
    am = rows[(rows["half"] == "AM") & (rows["resort"] == "DV")]
    pm = rows[(rows["half"] == "PM") & (rows["resort"] == "CY")]
    assert set(zip(am["date"], am["instructor"])) & set(zip(pm["date"], pm["instructor"]))


def test_nothing_says_demo_or_why(s):
    """Roundup is a real tool, and nothing in the ski files can hold a reason (for time off, a cover or a call-out)."""
    written = [p for p in s.folder.rglob("*") if p.is_file()]
    assert len(written) > 20
    for path in written:
        assert "demo" not in path.read_text(encoding="utf-8").casefold(), path.name
    for frame in (s.sheet, s.checkoffs, s.coverage, s.books):
        assert not [c for c in frame.columns if "reason" in c or "note" == c]
    assert not [r for r in s.body["records"] if set(r) & {"reason", "Reason__c", "notes"}]


@pytest.mark.parametrize("week", WEEKS)
def test_waitlists_on_two_or_three_days_a_week(s, week):
    o = s.offerings[(s.offerings["program_c"] == "Ski & Snowboard") & (s.offerings["waitlisted_c"] != "0")]
    days = {d[:10] for d in o["start_date_c"]} & _days(week)
    assert 2 <= len(days) <= 3


@pytest.mark.parametrize("week", WEEKS)
def test_the_seed_plants_the_three_ski_plans(s, snap, week):
    monday = ANCHOR + timedelta(days=7 * week)
    seed = sample_store.build_seed(snap.events, snap.staff, snap.window, week=monday)
    ev = snap.events.set_index("event_id")
    vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"])

    def found(plant: dict, event_id: str) -> pd.Series:
        e = ev.loc[event_id]
        assert e["source"] == "ski_schedule" and e["event_type"] == "individual lesson"
        assert e["start"].date() == monday + timedelta(days=plant["weekday"])
        assert (e["start"].hour < 12) == (plant["half"] == "AM")
        return e

    callout = [c for c in seed["confirmations"] if c["staff_id"] == SKI_SEED["callout"]["instructor"]]
    assert len(callout) == 1 and callout[0]["state"] == "declined" and callout[0]["note"] is None
    assert SKI_SEED["callout"]["instructor"] in found(SKI_SEED["callout"], callout[0]["event_id"])["staff"]
    for kind in ("published", "draft"):
        plant = SKI_SEED[kind]
        mine = [a for a in seed["assignments"] if a["value"] == plant["instructor"] and a["kind"] == "staff"]
        assert len(mine) == 1 and mine[0]["status"] == kind, kind
        e = found(plant, mine[0]["event_id"])
        assert not [p for p in e["staff"] if p not in vols]  # a lesson with no instructor
        sheet = _lessons(s, e["start"].date().isoformat(), plant["half"])
        term = sheet[sheet["title"] == e["title"]]["discipline"].iloc[0]
        assert term in s.checked[plant["instructor"]]
        name = next(n for n in SKI_CHECKOFFS if staff_id_for(n) == plant["instructor"])
        day = e["start"].date().isoformat()
        assert name in _on_grid_people(s, day) and name not in _busy(s, day, plant["half"])
        assert set(mine[0]) == {"event_id", "kind", "value", "status", "created_by_role"}
    # Nothing kept says why someone can't make it.
    assert set(callout[0]) == {"event_id", "staff_id", "state", "note", "by_role", "status", "created_at"}
    said = [r["summary"] for r in seed["audit_log"] if r["table_name"] == "confirmations" and "Corduroy" in r["summary"]]
    assert len(said) == 1 and said[0].startswith("Banks Corduroy can't make it: Snowboard lesson · ")
