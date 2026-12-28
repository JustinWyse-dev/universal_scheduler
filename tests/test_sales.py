"""Sales page sums (roundup/sales.py) and past group bookings (metabase.load_group_history).
Invented classes and groups only."""
from __future__ import annotations

import json
import re
from datetime import date, datetime

import pandas as pd
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, refresh, sales
from roundup.sources import metabase
from tests.test_pages import RUNNER, errors

TODAY = date(2026, 12, 7)
_n = 0


def _offering(day: str, clock: str, title: str, cap: int, booked: int, waitlisted: int = 0,
              status: str = "confirmed", program: str = "Recreation") -> dict:
    global _n
    _n += 1
    start = pd.Timestamp(f"{day} {clock}")
    return {"event_id": f"portal:t{_n}", "source": "portal", "status": status, "start": start,
            "end": start + pd.Timedelta(hours=2), "title": title, "program": program, "department": program,
            "capacity": cap, "booked": booked, "spots_remaining": cap - booked, "waitlisted": waitlisted,
            "group_name": "", "notes": ""}


def _group(day: str, name: str, stage: str, status: str = "estimate") -> dict:
    global _n
    _n += 1
    start = pd.Timestamp(day)
    return {"event_id": f"group:t{_n}", "source": "group_estimates", "status": status, "start": start,
            "end": start + pd.Timedelta(days=1), "title": f"{name} – Archery (estimate)", "program": "Archery",
            "department": "Recreation", "capacity": None, "booked": 10, "spots_remaining": None, "waitlisted": None,
            "group_name": name, "notes": f"Estimate from Salesforce opportunity · stage: {stage} · type: Group"}


def _events(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _window(events: pd.DataFrame, days: int = 14) -> pd.DataFrame:
    return sales.upcoming_offerings(events, pd.Timestamp(TODAY), pd.Timestamp(TODAY) + pd.Timedelta(days=days))


def test_open_spots_leave_out_full_cancelled_and_far_off_sessions():
    ev = _events([_offering("2026-12-08", "09:00", "Sample Climbing", 10, 4),
                  _offering("2026-12-09", "09:00", "Sample Climbing", 10, 10),             # full
                  _offering("2026-12-10", "09:00", "Sample Climbing", 10, 2, status="cancelled"),
                  _offering("2027-01-20", "09:00", "Sample Climbing", 10, 0)])              # past the window
    spots = sales.open_spots(_window(ev))
    assert list(spots["spots_remaining"]) == [6]


def test_each_class_gets_advice():
    ev = _events([*(_offering(f"2026-12-{d:02d}", "09:00", "Quiet Class", 10, 1) for d in (8, 9)),   # 10% booked
                  *(_offering(f"2026-12-{d:02d}", "13:00", "Busy Class", 4, 4, waitlisted=1) for d in (8, 9)),
                  _offering("2026-12-10", "09:00", "Steady Class", 10, 7)])
    advice = dict(zip(*[sales.by_class(_window(ev))[c] for c in ("title", "advice")]))
    assert advice == {"Quiet Class": sales.PUSH, "Busy Class": sales.ADD, "Steady Class": sales.ON_TRACK}
    first = sales.by_class(_window(ev)).iloc[0]
    assert first["title"] == "Quiet Class" and first["left"] == 18 and len(first["event_ids"]) == 2


def test_room_by_half_day_adds_up_spots_by_weekday():
    ev = _events([_offering("2026-12-08", "09:00", "A", 10, 4),    # Tuesday morning: 6
                  _offering("2026-12-15", "09:00", "A", 10, 8),    # Tuesday morning: 2
                  _offering("2026-12-08", "13:00", "A", 10, 9)])   # Tuesday afternoon: 1
    room = sales.room_by_half_day(_window(ev))
    assert room.to_dict("records") == [{"Day": "Tuesday", "Morning": 8, "Afternoon": 1}]


def test_group_follow_ups_need_a_stage_with_a_next_step():
    ev = _events([_group("2026-12-20", "Sample Club", "Deposit Due"),
                  _group("2026-12-21", "Demo School", "Confirmed"),                       # nothing to do
                  _group("2026-12-22", "Sample Troop", "Negotiation", status="cancelled"),
                  _group("2026-12-01", "Demo League", "Deposit Due")])                    # already past
    follow = sales.group_followups(ev, pd.Timestamp(TODAY))
    assert list(follow["group_name"]) == ["Sample Club"]
    assert follow.iloc[0]["step"] == C.SALES_STAGE_STEPS["deposit due"]


def test_the_stage_is_read_back_from_what_the_parser_wrote():
    ev = metabase.parse_group_estimate({"id": "x1", "service_date": "2026-12-20T00:00:00Z", "group_name": "Demo Club",
                                        "opp_stage": "Final Payment Due", "opp_type": "Group", "product_name": "Archery",
                                        "product_program_c": "Archery", "program_bucket": "REC", "exp_people": "8",
                                        "opp_days": "1"})
    assert metabase.group_stage(ev["notes"]) == "Final Payment Due"


def _history(rows: list[tuple[str, str, str]]) -> pd.DataFrame:
    return pd.DataFrame([{"date": pd.Timestamp(d), "group_name": g, "program": p, "department": "Recreation",
                          "people": 10.0, "kind": "Group"} for d, g, p in rows])


def test_leads_are_past_groups_not_booked_again_likeliest_first():
    history = _history([("2025-12-15", "Sample Middle School", "Archery"),     # same time last year
                        ("2026-05-01", "Demo Rotary Club", "Archery"), ("2026-06-01", "Demo Rotary Club", "Archery"),
                        ("2026-08-01", "Sample Scout Troop", "Climbing"),
                        ("2026-03-01", "Demo Youth League", "Archery"),        # booked again below
                        ("2023-01-01", "Sample Old Friends", "Archery")])     # too long ago
    events = _events([_group("2026-12-20", "demo youth league ", "Confirmed")])  # matched ignoring case and spaces
    leads = sales.group_leads(history, events, TODAY)
    assert list(leads["group_name"]) == ["Sample Middle School", "Demo Rotary Club", "Sample Scout Troop"]
    assert leads.iloc[0]["why"] == "Same time last year (Dec 2025)"
    assert leads.iloc[1]["why"] == "Came 2 times"
    assert sales.returning(history, events, TODAY) == (1, 4)


def test_past_group_bookings_keep_only_whitelisted_columns_and_drop_cancelled(tmp_path):
    pd.DataFrame([
        {"service_date": "2026-01-10T00:00:00Z", "group_name": "Sample Club", "opp_stage": "Closed Won",
         "opp_type": "Group", "product_program_c": "Archery", "program_bucket": "REC", "exp_people": "12",
         "opp_days": "1", "revenue": "999"},
        {"service_date": "2026-02-10T00:00:00Z", "group_name": "Demo School", "opp_stage": "Cancelled Pre-Signing",
         "opp_type": "Group", "product_program_c": "Archery", "program_bucket": "REC", "exp_people": "8",
         "opp_days": "1", "revenue": "999"},
    ]).to_csv(tmp_path / metabase.GROUP_HISTORY_FILE, index=False)
    h = metabase.load_group_history(tmp_path)
    assert list(h["group_name"]) == ["Sample Club"]
    assert "revenue" not in h.columns and h.iloc[0]["people"] == 12
    assert metabase.load_group_history(tmp_path / "missing").empty


def test_past_group_bookings_skip_names_that_look_like_a_private_party(tmp_path):
    pd.DataFrame([
        {"id": "h1", "service_date": "2026-01-10T00:00:00Z", "group_name": "Sample Family Outing",
         "opp_stage": "Final Payment Received", "opp_type": "Group", "product_program_c": "Archery",
         "program_bucket": "REC", "exp_people": "5", "opp_days": "1"},
        {"id": "h2", "service_date": "2026-01-11T00:00:00Z", "group_name": "Demo Rotary Club",
         "opp_stage": "Final Payment Received", "opp_type": "Group", "product_program_c": "Archery",
         "program_bucket": "REC", "exp_people": "9", "opp_days": "1"},
    ]).to_csv(tmp_path / metabase.GROUP_HISTORY_FILE, index=False)
    assert list(metabase.load_group_history(tmp_path)["group_name"]) == ["Demo Rotary Club"]


def _stage_history(staging, rows: list[list]) -> None:
    folder = staging / "metabase"
    folder.mkdir(parents=True, exist_ok=True)
    columns = [*metabase.GROUP_HISTORY_COLUMNS, "revenue"]  # a column outside the whitelist
    (folder / "group_history.json").write_text(json.dumps({"columns": columns, "rows": rows}), encoding="utf-8")


def test_refresh_writes_past_group_bookings_cleaned(tmp_path):
    staging, raw = tmp_path / "staging", tmp_path
    _stage_history(staging, [
        ["h1", "2026-01-10", "Sample Club", "Final Payment Received", "Group", "Archery", "REC", 12, 1, 999],
        ["h2", "2026-02-10", "Demo School", "Cancelled Pre-Signing", "Group", "Archery", "REC", 8, 1, 999],
        ["h3", "2026-03-10", "Sample Household Trip", "Final Payment Received", "Group", "Archery", "REC", 4, 1, 999],
        ["h1", "2026-01-10", "Sample Club", "Final Payment Received", "Group", "Archery", "REC", 12, 1, 999],
    ])
    refresh.write_metabase(staging, raw)
    out = pd.read_csv(raw / metabase.GROUP_HISTORY_FILE, dtype=str)
    assert list(out["group_name"]) == ["Sample Club"]          # one copy; cancelled and private gone
    assert list(out.columns) == metabase.GROUP_HISTORY_COLUMNS  # revenue never written


def test_refresh_keeps_the_last_past_bookings_when_they_were_not_pulled(tmp_path):
    staging, raw = tmp_path / "staging", tmp_path
    (staging / "metabase").mkdir(parents=True)
    kept = "id,service_date,group_name\nh9,2026-01-10,Sample Club\n"
    (raw / metabase.GROUP_HISTORY_FILE).write_text(kept, encoding="utf-8")
    refresh.write_metabase(staging, raw)
    assert (raw / metabase.GROUP_HISTORY_FILE).read_text(encoding="utf-8") == kept
    assert (raw / metabase.GROUP_FILE).exists()  # the other files are written as usual (empty here)


def test_open_spots_count_from_now_so_a_session_that_has_started_is_not_for_sale(monkeypatch, tmp_path):
    """The Sales page counts from Utah's clock, in sample mode too (it counted from midnight): at 11:00 AM on the
    sample's Wednesday the morning's ski lessons and the 10:30 pickleball class have started, so their spots are no
    longer for sale; the afternoon's still are."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 9, 11, 0))
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "sales")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = "Group reservations"
    at.session_state["sales_tab"] = "Open spots"  # Group reservations opens on Follow-ups
    at.run()
    assert errors(at) == []
    board = next(m.value for m in at.markdown if 'aria-label="Open spots"' in m.value)
    when = [re.sub(r"<span.*?</span>", "", c, flags=re.S).replace("\u00a0", " ").strip()  # "Last-minute" out
            for c in re.findall(r"<td data-label='When'>(.*?)</td>", board, flags=re.S)]
    today = [w for w in when if w.startswith("Wed Dec 9 ·")]
    assert "Wed Dec 9 · 12:30 PM" in today
    assert not [w for w in today if w.endswith((" 9:00 AM", " 10:30 AM"))]
