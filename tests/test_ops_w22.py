"""Wave 22, the operations pages: Lodge, Booking, Sales, Vehicles & rooms, Prepare files and About the data (items a
to j of the plan). Invented bookings and the committed sample only; data/raw/ points at an empty folder."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import access, catalog, data, fixfirst, resday, rules, ui
from roundup import config as C
from roundup.views import availability as A
from roundup.views import health, prepare, resources, sales as sales_view

from .conftest import ev, events, resources_df
from .test_pages import RUNNER, errors, run_page

DAY = date(2026, 12, 16)
RES = resources_df(("Board Room", "Board Room", "room"), ("MPR3", "MPR3", "room"),
                   ("Lodge Room 101", "Lodge Room 101", "lodge room"), ("Lodge Room 102", "Lodge Room 102", "lodge room"),
                   ("V02", "Van 2", "vehicle"))


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def _frame(found) -> pd.DataFrame:
    return pd.DataFrame([{**vars(v), "event_ids": list(v.event_ids), "key": v.key} for v in found],
                        columns=[*rules.VIOLATION_COLUMNS])


def _popovers(node) -> list[str]:
    """The labels of the pop-overs under a node (a block of type "popover")."""
    own = [node.proto.popover.label] if getattr(node, "type", None) == "popover" else []
    return own + [t for child in getattr(node, "children", {}).values() for t in _popovers(child)]


# ---------------------------------------------------------------------------
# a. Two holds on one place are a check, never "Double-booked"
# ---------------------------------------------------------------------------
def test_two_holds_make_no_overlap_and_are_counted_with_the_checks():
    d = DAY.isoformat()
    evs = events(ev("HOLD - Sample board", start=f"{d} 10:00", end=f"{d} 12:00", rooms=["Board Room"],
                    event_type="meeting", status="hold", event_id="h1"),
                 ev("HOLD - Sample planning", start=f"{d} 11:00", end=f"{d} 13:00", rooms=["Board Room"],
                    event_type="meeting", status="hold", event_id="h2"))
    hits = _frame(rules.check_room_double_booking(evs, RES))
    assert list(hits["severity"]) == ["check"]
    [lane] = [ln for ln in resday.lanes(evs, RES, DAY, hits=hits) if ln["name"] == "Board Room"]
    assert lane["overlaps"] == [] and "Double-booked" not in lane["line"]
    assert not [b for b in lane["bars"] if b["conflict"]]
    double, other = resources.split_hits(hits, RES, ["room"])
    assert double.empty and list(other["event_ids"].map(tuple)) == [("h1", "h2")]
    # Its words on Vehicles & rooms and Lodge's Fix first: "Two holds on Board Room, Wed Dec 16", with what to do.
    by_id = {e["event_id"]: e for e in evs.to_dict("records")}
    head, what = fixfirst.check_words(hits.iloc[0].to_dict(), by_id)
    assert head == "Two holds on Board Room, Wed Dec 16" and what.startswith("Decide which to confirm")
    assert resources.TWO_HOLDS == "\u24d8 Two holds"
    # A hold against a confirmed booking is still double-booked.
    mixed = events(ev("HOLD - Sample board", start=f"{d} 10:00", end=f"{d} 12:00", rooms=["Board Room"],
                      event_type="meeting", status="hold", event_id="h3"),
                   ev("Staff meeting", start=f"{d} 11:00", end=f"{d} 13:00", rooms=["Board Room"],
                      event_type="meeting", event_id="m1"))
    real = _frame(rules.check_room_double_booking(mixed, RES))
    assert list(real["severity"]) == ["conflict"]
    assert len(resources.split_hits(real, RES, ["room"])[0]) == 1


# ---------------------------------------------------------------------------
# b. A double-booking is dated the day the two meet (already so at the start of Wave 22: a guard)
# ---------------------------------------------------------------------------
def test_a_double_booking_is_dated_when_the_overlap_begins():
    stay = ev("Lodge Room 101 – Program", start="2026-12-13 15:00", end="2026-12-17 11:00", event_type="lodge stay",
              source="lodge", department="Lodge", rooms=["Lodge Room 101"], event_id="stay")
    joins = ev("Lodge Room 101 – Program", start="2026-12-15 15:00", end="2026-12-16 11:00", event_type="lodge stay",
               source="lodge", department="Lodge", rooms=["Lodge Room 101"], event_id="joins", group_name="Other")
    [hit] = rules.check_room_double_booking(events(stay, joins), RES)
    assert hit.date == date(2026, 12, 15)


# ---------------------------------------------------------------------------
# c. Lodge's Fix first takes the turnover check after its conflicts, numbered with them
# ---------------------------------------------------------------------------
def test_lodge_fix_first_numbers_the_turnover_check_after_the_conflicts():
    d = DAY.isoformat()
    cap = rules.turnover_limit()[0]
    stays = [ev(f"Lodge Room {200 + i} – Program", start="2026-12-14 15:00", end=f"{d} 10:00",
                event_type="lodge stay", source="lodge", department="Lodge", rooms=[f"Lodge Room {200 + i}"],
                event_id=f"s{i}") for i in range(cap + 2)]
    meeting = [ev("Staff meeting", start=f"{d} 13:00", end=f"{d} 14:00", rooms=["MPR3"], event_type="meeting",
                  event_id="a"),
               ev("PB - Pickleball Group", start=f"{d} 13:30", end=f"{d} 14:30", rooms=["MPR3"], event_id="b")]
    evs = events(*stays, *meeting)
    by_id = {e["event_id"]: e for e in evs.to_dict("records")}
    conflict = {"key": "k1", "rule_id": "room_double_booked", "rule": "Double-booked room", "date": DAY,
                "event_ids": ["a", "b"], "subject": "MPR3", "message": "MPR3 is booked twice.", "severity": "conflict"}
    turnover = {"key": "k2", "rule_id": "lodge_turnover", "rule": "Lodge turnover", "date": DAY,
                "event_ids": [f"s{i}" for i in range(cap + 2)], "subject": "Lodge",
                "message": f"{cap + 2} lodge rooms turn over.", "severity": "check"}
    items = fixfirst.order([], [], [conflict], by_id, DAY, now=pd.Timestamp(f"{d} 08:00"), checks=[turnover])
    assert [(i.n, i.kind) for i in items] == [(1, fixfirst.CONFLICT), (2, fixfirst.CHECK)]
    check = items[1]
    assert check.mark == "\u24d8" and check.head == f"{cap + 2} rooms turn over before 4:00 PM check-in"
    assert check.what == "2 more than housekeeping can turn in 6 hours."
    # Past check-in the turnover is done with: it leaves the list.
    late = fixfirst.order([], [], [], by_id, DAY, now=pd.Timestamp(f"{d} 16:30"), checks=[turnover])
    assert late == []
    assert "lodge_turnover" in fixfirst.CHECK_RULES


# ---------------------------------------------------------------------------
# d. The volunteer_unfilled recommendation names the volunteer team, never Prepare files
# ---------------------------------------------------------------------------
def test_volunteer_unfilled_says_ask_the_volunteer_team_to_offer_it():
    soon = ev("IC - Group One", notes="Interns/Volunteer: 2 needed")
    [hit] = rules.check_volunteer_unfilled(events(soon), date(2026, 12, 8))
    assert hit.recommendation == "Ask the volunteer team to offer it."
    assert "Prepare files" not in hit.recommendation and "HandsOn Connect" not in hit.recommendation


# ---------------------------------------------------------------------------
# e. Booking's words: short support levels, programs by name, an icon in place of ✓ and ?
# ---------------------------------------------------------------------------
def test_booking_support_choices_programs_and_cell_words():
    assert [A._SUPPORT_SHORT[lv] for lv in C.SUPPORT_LEVELS] == ["I · independent", "II · some support",
                                                                "III · one-to-one"]
    # Short enough for Find a time's one row at 1366 px: the longest is the plan's own "II · some support".
    assert max(len(A._SUPPORT_SHORT[lv]) for lv in C.SUPPORT_LEVELS) <= len("II · some support")
    assert A._SUPPORT_HELP["III"] == "Level III · one-to-one support"  # the long words stay for the card and help
    assert all("(" not in A._program_label(code) for code in C.PROGRAMS)
    assert A._program_label("AR") == "Archery"
    assert A._code_of_label("Archery") == A._code_of_label("Archery (AR)") == "AR"  # a saved old label still works
    row = {"date": DAY, "block": "9:00–10:15 AM", "code": "AR", "status": "Open", "staff_free": 3, "staff_needed": 2,
           "reasons": "", "spots_left": None, "started": False}
    mark, word, _ = A.cell_words(row, size=8, closed={})
    assert (mark, word) == (A.OPEN_MARK, "Open · 3 staff free")
    ask = A.cell_words({**row, "status": "Request only", "reasons": "Needs approval."}, size=8, closed={})
    assert ask[:2] == (A.ASK_MARK, "By request")
    for m, w in (ask[:2], (mark, word)):
        assert "✓" not in m + w and "?" not in m + w
    assert (A.OPEN_MARK, A.ASK_MARK) == ("available", "waiting")
    assert "event_available" in A.said_html(mark, word) and "hourglass_top" in A.said_html(*ask[:2])


# ---------------------------------------------------------------------------
# f. After Copy for Salesforce one line says what was copied
# ---------------------------------------------------------------------------
def test_copy_for_salesforce_says_what_was_copied(monkeypatch, tmp_path):
    from .test_booking_grid import MON, _page, _plain, _use_first_open
    at = _page(monkeypatch, tmp_path)
    block = _use_first_open(at)
    assert not [m for m in at.markdown if "rb-bk-copied" in m.value]  # nothing said before the click
    at.button(key="bk_copy").click().run()
    assert errors(at) == []
    [line] = [_plain(m.value) for m in at.markdown if "rb-bk-copied" in m.value]
    assert f"Copied: Archery · {MON:%a %b} {MON.day} · " in line and "12 people · Level II" in line
    assert _plain(ui.keep_together(block)) in line or block in line
    assert A.copied_words({"code": "AR", "day": "2026-12-19", "block": "10:00 AM–12:00 PM", "size": 12,
                           "support": "II"}) == "Copied: Archery · Sat Dec 19 · 10:00 AM–12:00 PM · 12 people · Level II"


# ---------------------------------------------------------------------------
# g. Sales' program picker names programs, never a code in brackets (already so: a guard)
# ---------------------------------------------------------------------------
def test_sales_program_picker_labels_have_no_codes():
    labels = [A._choice_label(c) for c in [*C.PROGRAMS, A.ANY_PROGRAM]]
    assert labels and not [lb for lb in labels if "(" in lb]
    assert sales_view.title_words(14) == "Sales · Next 14 days"


# ---------------------------------------------------------------------------
# h. Prepare files' Added line names the booking
# ---------------------------------------------------------------------------
def test_prepare_files_added_line_names_the_booking():
    ctx = SimpleNamespace(snap=SimpleNamespace(resources=None), _names={"pat": "Pat Example"},
                          staff_name=lambda sid: "Pat Example")
    booking = {"title": "AR - Morning Group", "program_code": "AR", "event_type": "day group"}
    said = prepare.added_words(ctx, booking, "Staff swap", "person", "", person="pat")
    assert said == "Added: Pat E. on Archery · Morning Group."
    assert "AR -" not in said
    assert prepare.added_words(ctx, booking, "Capacity", "number", "6") == \
        "Added: capacity to 6 on Archery · Morning Group."


# ---------------------------------------------------------------------------
# i. About the data: plain dates, no empty column, your rules first, the label after the name
# ---------------------------------------------------------------------------
def test_about_the_data_window_columns_and_unread_sources():
    assert health.window_words(("2026-12-14", "2027-01-18")) == "Dec 14 to Jan 18"
    assert health.window_words(("", "")) == "unknown"
    table = pd.DataFrame({"Title": ["A thing"], "Calendar": ["Sample"], "Link": [""]})
    assert list(health.filled_columns(table).columns) == ["Title", "Calendar"]
    assert list(health.filled_columns(table.assign(Link=["https://example.org"])).columns) == [
        "Title", "Calendar", "Link"]
    bad = data.SourceTime("ski", "Ski sheet", "2026-12-14T06:00:00", ok=False, note="Mon Dec 14")
    line = health.source_line(bad)
    assert "block</span>" in line and "Couldn&#x27;t read: Ski sheet" in line
    assert "rb-unread" in line
    good = data.SourceTime("outlook", "Outlook shared calendars", "2026-12-14T06:00:00")
    assert "Couldn" not in health.source_line(good) and "block</span>" not in health.source_line(good)


def _rules_tables(at) -> list[pd.DataFrame]:
    return [d.value for d in at.dataframe if "Exception approved by" in d.value.columns]


def test_about_the_data_shows_lodges_rules_first_and_folds_the_rest(monkeypatch):
    at = run_page(monkeypatch, "health", "Lodge & operations")
    assert errors(at) == []
    own, rest = _rules_tables(at)
    names = {r.name for k, r in catalog.rules().items() if k in ui.LODGE_RULES}
    assert set(own["Rule"]) == names
    [box] = [e for e in at.expander if e.label.startswith("Other rules (")]
    assert box.label == f"Other rules ({len(rest)})" and len(own) + len(rest) == len(catalog.rules())
    # The rule's name first, a ski rule's label after it.
    assert "Booked in Salesforce, not on the ski sheet · AUD-01" in set(rest["Rule"])
    window = [m.value for m in at.markdown if "**Window:**" in m.value]
    assert window and not [w for w in window if "2026-" in w or "2027-" in w]
    # Leadership has no rules of its own here: one list, nothing folded.
    lead = run_page(monkeypatch, "health", "Leadership")
    assert len(_rules_tables(lead)) == 1 and not [e for e in lead.expander if e.label.startswith("Other rules")]


def test_the_volunteer_team_sees_volunteer_unfilled_first(monkeypatch):
    at = run_page(monkeypatch, "health", "Volunteer team")
    assert errors(at) == []
    own, _ = _rules_tables(at)
    assert catalog.rule("volunteer_unfilled").name in set(own["Rule"])


# ---------------------------------------------------------------------------
# j. A phone with extra-large text: each page's filters in one "Filters (N on)" pop-over
# ---------------------------------------------------------------------------
def _phone(monkeypatch, page: str, role: str, **state) -> AppTest:
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 14, 7, 0))
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    at.session_state["rb_access"] = access.Settings(text="xlarge")
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


@pytest.mark.parametrize("page,role", [("availability", "Group reservations"), ("sales", "Leadership"),
                                       ("resources", "Lodge & operations")])
def test_on_a_phone_with_large_text_the_filters_fold_into_one_pop_over(monkeypatch, page, role):
    at = _phone(monkeypatch, page, role)
    assert errors(at) == []
    found = [lb for lb in _popovers(at.main) if lb.startswith("Filters")]
    assert len(found) == 1, _popovers(at.main)
    assert found[0] == "Filters" or found[0].startswith("Filters (") and found[0].endswith(" on)")
    if page == "availability":
        box = at.selectbox(key="avail_support")
        assert box.options == ["I · independent", "II · some support", "III · one-to-one"]
