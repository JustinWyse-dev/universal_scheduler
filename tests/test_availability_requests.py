"""Instructors and volunteers send their availability; program managers ask for it and track who has.
Invented people only (the page tests run the invented sample, with data/raw/ pointed at an empty folder)."""
from __future__ import annotations

import html
import re
from datetime import date, time, timedelta

import pandas as pd
import pytest

from roundup import avail, planning
from roundup import config as C
from roundup.store import NotAllowed, Store
from roundup.views import my_availability
from tests.conftest import ev, events
from tests.test_pages import errors, h1s, open_as, pinned, run_page  # noqa: F401  (pinned: a fixture)

PM, STAFF, VOL = "Program manager", "Staff member", "Volunteer"
MON = date(2027, 1, 4)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def fresh() -> Store:
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def staff() -> pd.DataFrame:
    return pd.DataFrame([
        {"staff_id": "ash-ridge", "name": "Ash Ridge", "role": "instructor", "department": "Recreation"},
        {"staff_id": "bay-cedar", "name": "Bay Cedar", "role": "instructor", "department": "Recreation"},
        {"staff_id": "cy-dune", "name": "Cy Dune", "role": "instructor", "department": "Equestrian"},
        {"staff_id": "dee-fern", "name": "Dee Fern", "role": "volunteer", "department": "Volunteers"},
    ])


def test_ticks_become_hours_and_plain_words():
    grid = {0: {"Morning", "Afternoon"}, 2: {"Evening"}, 5: set(C.AVAILABILITY_PARTS)}
    spans = avail.grid_to_spans(grid)
    assert (0, "08:00", "17:00") in spans and (2, "17:00", "20:00") in spans and (5, "08:00", "20:00") in spans
    assert avail.summary(grid, [MON, MON]) == "Mon: mornings and afternoons · Wed: evenings · Sat: all day · 2 dates off"
    assert avail.summary({}) == "Not available"
    back = avail.spans_to_grid({0: [(time(8), time(17))], 2: [(time(17), time(20))]})
    assert back[0] == {"Morning", "Afternoon"} and back[2] == {"Evening"} and back[1] == set()


def test_an_instructor_sends_a_week_and_a_manager_approves_it():
    db = fresh()
    rid = db.submit_availability(STAFF, "ash-ridge", "ash-ridge", spans=[(0, "08:00", "12:00")],
                                 off_days=[date(2027, 1, 11)], effective_from=MON, summary="Mon: mornings")
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "ash-ridge", MON) is None  # waiting: nothing judged yet
    assert db.get("availability_responses", rid)["status"] == "proposed"
    with pytest.raises(NotAllowed):
        db.decide_submission(rid, STAFF, True, "nope")
    db.decide_submission(rid, PM, True, "Approved")
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "ash-ridge", MON) == [(time(8), time(12))]
    assert planning.hours_on(plans, "ash-ridge", date(2027, 1, 5)) == []      # Tuesday: not ticked
    assert planning.hours_on(plans, "ash-ridge", date(2027, 1, 11)) == []     # the date off
    with pytest.raises(NotAllowed):  # nobody sends someone else's
        db.submit_availability(STAFF, "ash-ridge", "bay-cedar", spans=[], off_days=[], effective_from=MON)


def test_a_new_week_replaces_the_old_one_from_its_start_date():
    db = fresh()
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "08:00", "17:00"), (1, "08:00", "17:00")],
                           off_days=[], effective_from=MON)
    later = date(2027, 2, 1)
    db.submit_availability(PM, "", "ash-ridge", spans=[(2, "12:00", "17:00")], off_days=[], effective_from=later)
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "ash-ridge", MON) == [(time(8), time(17))]           # the old week, before
    assert planning.hours_on(plans, "ash-ridge", later) == []                            # Monday after: off
    assert planning.hours_on(plans, "ash-ridge", date(2027, 2, 3)) == [(time(12), time(17))]


def test_a_week_for_a_set_period_only_covers_those_dates():
    db = fresh()
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "08:00", "17:00")], off_days=[], effective_from=MON)
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "17:00", "20:00")], off_days=[],
                           effective_from=date(2027, 1, 11), effective_to=date(2027, 1, 17))
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "ash-ridge", date(2027, 1, 11)) == [(time(17), time(20))]
    assert planning.hours_on(plans, "ash-ridge", date(2027, 1, 18)) == [(time(8), time(17))]  # back to regular
    assert avail.week_spans(plans, "ash-ridge", date(2027, 1, 11))[0] == [(time(17), time(20))]


def test_a_volunteers_availability_needs_no_approval():
    db = fresh()
    rid = db.submit_availability(VOL, "dee-fern", "dee-fern", spans=[(5, "08:00", "12:00")], off_days=[],
                                 effective_from=MON, summary="Sat: mornings")
    assert db.get("availability_responses", rid)["status"] == "approved"
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "dee-fern", date(2027, 1, 9)) == [(time(8), time(12))]
    with pytest.raises(NotAllowed):
        db.add("availability_requests", VOL, "nope", title="x", audience="volunteers", first_day=MON,
               last_day=MON, due_day=MON)


def test_requests_reach_the_right_people_and_track_who_answered():
    db = fresh()
    req_id = db.add("availability_requests", PM, "Asked Recreation instructors", title="Winter", audience="instructors",
                    department="Recreation", first_day=MON, last_day=date(2027, 3, 28), due_day=date(2026, 12, 20),
                    status="open", created_by_role=PM)
    plans = planning.Plans.from_store(db)
    req = db.get("availability_requests", req_id)
    people = staff()
    assert list(avail.audience(people, req)["staff_id"]) == ["ash-ridge", "bay-cedar"]
    assert avail.requests_for(plans, people.iloc[0].to_dict(), date(2026, 12, 16))[0]["id"] == req_id
    assert avail.requests_for(plans, people.iloc[2].to_dict(), date(2026, 12, 16)) == []   # other program
    db.submit_availability(STAFF, "ash-ridge", "ash-ridge", spans=[(0, "08:00", "12:00")], off_days=[],
                           effective_from=MON, effective_to=date(2027, 3, 28), request_id=req_id, summary="Mon")
    db.submit_availability(STAFF, "bay-cedar", "bay-cedar", spans=[], off_days=[], effective_from=MON,
                           request_id=req_id, kind="no_change", summary="No change")
    table = avail.status_table(planning.Plans.from_store(db), people, req)
    assert dict(zip(table["staff_id"], table["status"])) == {"ash-ridge": "proposed", "bay-cedar": "approved"}
    assert avail.progress(table) == {"total": 2, "sent": 1, "waiting": 1, "missing": 0}
    hidden = avail.status_table(planning.Plans.from_store(db), people, {**req, "audience": "volunteers"}, names=False)
    assert list(hidden["Person"]) == ["Volunteer 1"] and "Dee" not in " ".join(hidden.astype(str).sum())


def test_coverage_counts_free_off_and_unknown():
    db = fresh()
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "08:00", "12:00")], off_days=[], effective_from=MON)
    cov = avail.coverage(planning.Plans.from_store(db), ["ash-ridge", "bay-cedar"], MON, MON)
    morning = cov[cov["part"] == "Morning"].iloc[0]
    assert (morning["free"], morning["off"], morning["unknown"]) == (1, 0, 1)
    assert (morning["free_ids"], morning["unknown_ids"]) == (["ash-ridge"], ["bay-cedar"])  # who, for staff
    evening = cov[cov["part"] == "Evening"].iloc[0]
    assert (evening["free"], evening["off"], evening["free_ids"]) == (0, 1, [])


# ---------------------------------------------------------------------------
# Only a change is sent: a day left as it is keeps its exact hours (A2-01), and "not available at all" is
# never sent by accident (A2-02)
# ---------------------------------------------------------------------------
def test_an_untouched_day_keeps_its_exact_hours_and_only_a_changed_day_is_its_ticks():
    on_file = {2: [(time(10, 30), time(18, 30))], 3: [(time(9), time(17))], 4: [(time(8), time(11))]}
    before = avail.spans_to_grid(on_file)
    assert before[2] == {"Afternoon"} and before[4] == {"Morning"}  # the grid only shows them rounded
    assert avail.merge_spans(on_file, before, before) == [(2, "10:30", "18:30"), (3, "09:00", "17:00"),
                                                          (4, "08:00", "11:00")]
    after = {**before, 3: {"Morning"}, 5: {"Evening"}}
    assert avail.changed_days(before, after) == [3, 5]
    sent = avail.merge_spans(on_file, before, after)
    assert sent == [(2, "10:30", "18:30"), (3, "08:00", "12:00"), (4, "08:00", "11:00"), (5, "17:00", "20:00")]
    assert avail.week_summary(sent, [MON]) == ("Wed: 10:30 AM–6:30 PM · Thu: mornings · Fri: 8:00 AM–11:00 AM · "
                                               "Sat: evenings · 1 date off")
    assert avail.day_hours(avail.as_list(on_file))[0] == "Wed\u00a010:30 AM–6:30 PM"
    whole = avail.grid_to_spans({0: {"Morning", "Afternoon"}, 6: set(C.AVAILABILITY_PARTS)})
    assert avail.week_summary(whole) == "Mon: mornings and afternoons · Sun: all day"
    assert avail.week_summary([]) == "Not available"


def test_bookings_the_hours_sent_would_leave_out_are_found():
    wed, fri = "2027-01-06", "2027-01-08"
    evs = events(ev(title="IN - Early", start=f"{wed} 10:30", end=f"{wed} 11:30", staff=["ash-ridge"]),
                 ev(title="IN - Inside", start=f"{wed} 13:00", end=f"{wed} 14:00", staff=["ash-ridge"]),
                 ev(title="IN - Shift", start=f"{wed} 07:00", end=f"{wed} 15:00", staff=["ash-ridge"],
                    event_type="staff shift"),
                 ev(title="IN - Theirs", start=f"{wed} 10:30", end=f"{wed} 11:30", staff=["bay-cedar"]),
                 ev(title="IN - Called off", start=f"{wed} 18:00", end=f"{wed} 19:00", staff=["ash-ridge"],
                    status="cancelled"),
                 ev(title="IN - Friday", start=f"{fri} 10:30", end=f"{fri} 11:30", staff=["ash-ridge"]))
    spans = [(2, "12:00", "17:00"), (4, "08:00", "12:00")]
    two_weeks = MON + timedelta(days=13)
    # Wednesday's hours changed: the lesson before noon falls outside (a shift is the working time itself).
    assert list(avail.outside_hours(evs, "ash-ridge", spans, [2], [], MON, two_weeks)["title"]) == ["IN - Early"]
    # A date they can't make: whatever they're booked on then.
    assert list(avail.outside_hours(evs, "ash-ridge", spans, [], [date(2027, 1, 8)], MON, two_weeks)["title"]) == \
        ["IN - Friday"]
    assert avail.outside_hours(evs, "ash-ridge", spans, [], [], MON, two_weeks).empty  # nothing changed
    assert avail.outside_hours(evs, "ash-ridge", spans, [2], [], MON, MON + timedelta(days=1)).empty  # past the end


def test_who_has_a_regular_week_on_file():
    db = fresh()
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "08:00", "12:00")], off_days=[], effective_from=MON)
    db.submit_availability(PM, "", "bay-cedar", spans=[(0, "08:00", "12:00")], off_days=[], effective_from=MON,
                           effective_to=MON + timedelta(days=6))  # an answer for set dates, not a regular week
    db.submit_availability(VOL, "dee-fern", "dee-fern", spans=[(5, "08:00", "12:00")], off_days=[],
                           effective_from=MON)
    plans = planning.Plans.from_store(db)
    assert avail.with_regular_week(plans, ["dee-fern", "bay-cedar", "ash-ridge", "cy-dune"], MON) == \
        ["dee-fern", "ash-ridge"]


# ---------------------------------------------------------------------------
# The pages, on the invented sample
# ---------------------------------------------------------------------------
def _store(at) -> Store:
    return at.session_state["_rb_store_sample"]


def _plans(at) -> planning.Plans:
    return planning.Plans.from_store(_store(at))


def _today():
    from roundup import data
    snap = data.load_snapshot("sample")
    return data.app_today(snap.events, snap.mode, snap.window)


def _plain(text: str) -> str:
    """Words as read: no-break spaces as spaces, no word joiners, no markup, no icon names."""
    text = re.sub(r"<span class=['\"]rb-ms[^>]*>[^<]*</span>", "", str(text))
    return html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\u00a0", " ").replace("\u2060", "")


def _said(at) -> list[str]:
    """What a click did, said in place under the buttons (assign.done_html), as words."""
    return [_plain(m.value) for m in at.markdown if "rb-done" in m.value]


def _edit(at, key: str, rows: dict[int, dict[str, bool]]):
    """Tick or untick parts of days in the weekly grid, as the browser sends an edit."""
    at.session_state[key] = {"edited_rows": {str(r): c for r, c in rows.items()}, "added_rows": [],
                             "deleted_rows": []}
    return at.run()


def _booked_staff_member(at) -> tuple[str, int]:
    """A staff member with hours on file this week and a booking (not a shift) inside them, on a weekday in the
    next 60 days: (their id, that weekday)."""
    from roundup import data
    snap, plans, today = data.load_snapshot("sample"), _plans(at), _today()
    ev_ = snap.events
    soon = ev_[(ev_["start"] >= pd.Timestamp(today)) & (ev_["start"] < pd.Timestamp(today + timedelta(days=60)))
               & ~ev_["all_day"].astype(bool) & (ev_["status"] != "cancelled")
               & ~ev_["event_type"].isin(C.SHIFT_LIKE_TYPES)]
    for sid in snap.staff.loc[snap.staff["role"] != "volunteer"].sort_values("name")["staff_id"]:
        spans = avail.week_spans(plans, sid, today)
        if not spans:
            continue
        ticks = avail.spans_to_grid(spans)
        for e in soon[planning.on_mask(soon, sid)].to_dict("records"):
            wd = e["start"].weekday()
            if ticks[wd] and any(a <= e["start"].time() and e["end"].time() <= b for a, b in spans.get(wd, [])):
                return sid, wd
    raise AssertionError("the sample has no staff member booked inside their hours")


def test_the_regular_week_sends_only_a_change_and_keeps_every_other_days_exact_hours(monkeypatch, pinned):
    sid, wd = _booked_staff_member(run_page(monkeypatch, "my-availability", STAFF))
    at = open_as(monkeypatch, "my-availability", STAFF, view_person=sid)
    at.radio(key=f"ma_for_{sid}").set_value("open").run()
    assert errors(at) == []
    send, same = at.button(key=f"ma_send_{sid}"), at.button(key=f"ma_same_{sid}")
    assert send.disabled and send.help == "Change a tick or pick a date to send."  # untouched: nothing to send
    assert not same.disabled  # for the regular week too, once something is on file
    db, today = _store(at), _today()
    on_file = avail.week_spans(_plans(at), sid, today)
    # The exact hours on file are said once, at the top ("Your usual week: …"), never again over the grid.
    [usual] = [_plain(m.value) for m in at.markdown if "rb-usual" in m.value]
    assert _plain(my_availability.usual_words(on_file)) in usual
    assert all(_plain(f"{avail._clock(a)}–{avail._clock(b)}") in usual for _, a, b in avail.as_list(on_file))
    assert not any("On file" in _plain(c.value) for c in at.caption)
    for c in at.caption:  # a time never splits across two lines: "5:00 / PM" (375 px, extra-large text)
        assert not re.search(r"\d (AM|PM)", c.value), c.value
    n = len(db.rows("availability_responses"))
    same.click().run()
    assert errors(at) == [] and len(db.rows("availability_responses")) == n  # nothing written
    assert "Your hours on file stand." in _said(at)
    # Untick the day they're booked: the booking is listed, and Send waits for "Send anyway".
    _edit(at, f"ma_grid_{sid}_open", {wd: {p: False for p in avail.spans_to_grid(on_file)[wd]}})
    assert errors(at) == []
    assert any("outside what you're sending" in m.value for m in at.markdown)
    send = at.button(key=f"ma_send_{sid}")
    assert send.disabled and "Send anyway" in send.help
    at.checkbox(key=f"ma_anyway_{sid}_open").check().run()
    at.button(key=f"ma_send_{sid}").click().run()
    assert errors(at) == [] and "Sent: a program manager will approve it." in _said(at)
    sent = db.rows("availability_responses", staff_id=sid).iloc[-1]
    assert sent["status"] == "proposed"
    rows = db.rows("availability_patterns", submission_id=sent["submission_id"])
    got = sorted((int(r["weekday"]), str(r["start_time"]), str(r["end_time"])) for r in rows.to_dict("records"))
    assert got == [x for x in avail.as_list(on_file) if x[0] != wd]  # every other day exactly as on file


def test_a_volunteers_empty_answer_is_sent_only_after_a_yes(monkeypatch, pinned):
    from roundup import data
    probe = run_page(monkeypatch, "my-availability", VOL)
    db, plans = _store(probe), _plans(probe)
    reqs = db.rows("availability_requests")
    req = reqs[(reqs["audience"] == "volunteers") & (reqs["status"] == "open")].iloc[0]
    rid, first = int(req["id"]), planning._d(req["first_day"])
    staff = data.load_snapshot("sample").staff
    sid = next(s for s in staff.loc[staff["role"] == "volunteer"].sort_values("name")["staff_id"]
               if avail.latest_response(plans, s, rid) is None and avail.week_spans(plans, s, first) is None)
    at = open_as(monkeypatch, "my-availability", VOL, view_volunteer=sid)
    assert errors(at) == [] and at.radio(key=f"ma_for_{sid}").value == f"req-{rid}"
    send = at.button(key=f"ma_send_{sid}")
    assert send.disabled and "I can't help on any of these dates" in send.help  # nothing ticked: never "Send"
    tag = f"{sid}_{rid}"
    assert at.button(key=f"ma_none_send_{tag}").disabled
    n = len(db.rows("availability_responses", staff_id=sid))
    at.checkbox(key=f"ma_none_ok_{tag}").check().run()
    assert not at.button(key=f"ma_none_send_{tag}").disabled
    # The yes taken back as the button is pressed: a volunteer's answer counts at once, so nothing is sent.
    at.checkbox(key=f"ma_none_ok_{tag}").uncheck()
    at.button(key=f"ma_none_send_{tag}").click().run()
    assert errors(at) == [] and len(db.rows("availability_responses", staff_id=sid)) == n
    assert any(line.startswith("Not sent") for line in _said(at))
    at.checkbox(key=f"ma_none_ok_{tag}").check().run()
    at.button(key=f"ma_none_send_{tag}").click().run()
    assert errors(at) == []
    sent = db.rows("availability_responses", staff_id=sid).iloc[-1]
    assert (sent["status"], int(sent["request_id"]), sent["details"]) == ("approved", rid, "Not available")
    assert db.rows("availability_patterns", submission_id=sent["submission_id"]).empty
    assert planning.hours_on(_plans(at), sid, first) == []  # counted at once: not available then


def test_a_planners_picker_starts_empty_with_their_own_programs_first(monkeypatch, pinned):
    from roundup import data
    at = run_page(monkeypatch, "my-availability", PM)
    assert errors(at) == []
    pick = at.selectbox(key="ma_person")
    assert pick.value is None and pick.placeholder == "Pick a person"
    assert _plain(h1s(at)[0]).endswith("Someone's availability")
    # Said as My schedule's empty picker says it: one info line with the same icon.
    assert [i.value for i in at.info] == ["Pick a person to see their availability."]
    assert not [b for b in at.button if (b.key or "").startswith("ma_send_")]
    staff = data.load_snapshot("sample").staff
    progs = list(at.session_state["view_depts"])
    roles = [o.rsplit(" · ", 1)[1] for o in pick.options]
    split = roles.index("volunteer")
    assert set(roles[split:]) == {"volunteer"} and "volunteer" not in roles[:split]
    names = [o.rsplit(" · ", 1)[0] for o in pick.options[:split]]
    mine = staff[(staff["role"] != "volunteer") & staff["department"].isin(progs)]
    assert names == sorted(names) and sorted(names) == sorted(mine["name"])
    sid = mine.sort_values("name").iloc[0]["staff_id"]
    pick.set_value(sid).run()
    assert errors(at) == [] and at.button(key=f"ma_send_{sid}")
    assert _plain(h1s(at)[0]).endswith(f"{mine.set_index('staff_id').loc[sid, 'name']}'s availability")


# ---------------------------------------------------------------------------
# Team availability: Coverage starts on this week's Monday or on the request's first day (A1-10)
# ---------------------------------------------------------------------------
def _board_days(at) -> list[str]:
    [board] = [m.value for m in at.markdown if "rb-cov" in m.value and "<table" in m.value]
    return re.findall(r"<th scope='row' class='rb-name'>([^<]+)</th>", board)


def test_coverage_starts_on_the_requests_first_day_or_this_week_and_says_when_nothing_is_on_file(monkeypatch, pinned):
    from roundup import data
    at = open_as(monkeypatch, "team", "Volunteer team", team_tabs="Coverage")  # only the open tab is drawn
    assert errors(at) == []
    db, today = _store(at), _today()
    reqs = db.rows("availability_requests")
    req = reqs[(reqs["audience"] == "volunteers") & (reqs["status"] == "open")].iloc[0]
    first = planning._d(req["first_day"])
    # Coverage starts this week; "Start on its first day" moves it to an open request's dates (Wave 22).
    from roundup.views import team_availability as ta
    assert first > today
    at.selectbox(key="team_cov_req").set_value(str(int(req["id"]))).run()
    at.toggle(key="team_cov_req_from").set_value(True).run()
    assert errors(at) == [] and _board_days(at)[0] == f"{first:%a %b} {first.day}"
    assert any(req["title"] in _plain(c.value) for c in at.caption)  # why it doesn't start this week
    at.toggle(key="team_cov_req_from").set_value(False).run()
    at.selectbox(key="team_cov_req").set_value(ta.EVERYONE).run()
    # The request closed: from this week's Monday. Nobody has anything on file for these dates, so no grid of
    # zeros ("nobody free") but a plain line and a way to ask.
    db.update("availability_requests", int(req["id"]), "Volunteer team", "Closed", status="closed")
    at.run()
    assert errors(at) == []
    staff = data.load_snapshot("sample").staff
    vols = list(staff.loc[staff["role"] == "volunteer", "staff_id"])
    monday = today - timedelta(days=today.weekday())
    cov = avail.coverage(_plans(at), vols, monday, monday + timedelta(days=13))
    assert all(set(vols) <= set(found) for found in cov["unknown_ids"])
    assert not [m for m in at.markdown if "rb-cov" in m.value and "<table" in m.value]
    assert any("No volunteer has sent availability for these dates yet." in m.value for m in at.markdown)
    # By person counts volunteers' regular weeks, never names them, and asks the same way.
    at.segmented_control(key="team_cov_view").set_value("By person").run()
    assert errors(at) == []
    have = avail.with_regular_week(_plans(at), vols, today)
    line = f"{len(have)} of {len(vols)} volunteers" if have else "No volunteer has a regular week on file yet."
    assert any(line in _plain(m.value) for m in at.markdown)
    at.button(key="team_wk_ask").click().run()
    assert errors(at) == []
    assert (at.session_state["team_tabs"], at.session_state["team_ask_open"], at.session_state["team_ask_who"]) == \
        ("Requests", True, "Volunteers")


def test_coverage_says_why_it_starts_later_with_one_period():
    from roundup.views import team_availability as ta
    line = _plain(ta.from_line(date(2027, 1, 18), "Winter session availability"))
    assert line == "From Mon Jan 18, the first day asked for in “Winter session availability.”"
    assert _plain(ta.from_line(date(2027, 1, 18), "Lessons · G.S.")).endswith("“Lessons · G.S.”")  # never "G.S.”."
    assert "Jan\u00a018" in ta.from_line(date(2027, 1, 18), "x")  # a date never splits across two lines


def test_coverage_starts_on_this_weeks_monday(monkeypatch, pinned):
    """Coverage shows the whole week it is in: from this week's Monday (the day picked, if later, its week's), or
    an open request's first day when that comes later."""
    at = open_as(monkeypatch, "team", PM, query={"day": "2026-12-07"}, team_tabs="Coverage")
    assert errors(at) == []
    days = _board_days(at)
    today = _today()
    monday = today - timedelta(days=today.weekday())
    reqs = _store(at).rows("availability_requests")
    assert days
    first = days[0]
    assert first == f"{monday:%a %b} {monday.day}" or any(
        first == f"{planning._d(d):%a %b} {planning._d(d).day}" for d in reqs["first_day"])
    week_ago = monday - timedelta(days=1)
    assert f"{week_ago:%a %b} {week_ago.day}" not in days  # never the week before
