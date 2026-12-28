"""Wave 22, a person's own pages (views/my_schedule.py, my_availability.py, volunteer_day.py):

a. time off from every source asks for no answer on My schedule (the ski sheet's OFF row, not only Roundup's own);
b. a planner's picker never guesses: a name typed and Enter opens nobody and lists who matches;
c. no tiles on My schedule, and a booking with a conflict says so on its row;
d. a person's own rows read in words (no program code alone, never "supervisor AM/PM");
e. a day the center is closed reads "Closed: Christmas Day" on My schedule and Someone's schedule;
f. My availability says the usual week once, in words, and the approval line names no page;
g. no empty "Waiting for approval", and the calendar file sits in the side column on a computer;
h. a volunteer's Home says the volunteer team offers spots, and their own shifts never name another volunteer;
i. on a phone or with larger text, My availability's parts are whole words, never a narrow table.

Invented people and bookings, or the invented sample, which is never named here: it is searched for what a test
needs (data/raw/ pointed at an empty folder, the clock pinned to a Wednesday morning, Dec 16, 2026)."""
from __future__ import annotations

import html
import re
from collections import Counter
from datetime import date, time, timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, planning, rules, store, ui
from roundup.views import my_availability as ma
from roundup.views import my_schedule as my
from roundup.views import volunteer_day

from .conftest import ev, events
from .test_pages import errors, h1s, open_as
from .test_ski_time import MON as SKI_MON, sample, time_off  # noqa: F401  (fixtures)
from .test_todo import NOW, PM, STAFF, VOL, context, fresh
from .test_words import codes_in


@pytest.fixture
def mine(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)   # never the real time of day
    return data.load_snapshot("sample")


def plain(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(text))).replace("\u00a0", " ").replace("\u2060", "")
    return re.sub(r"\s+", " ", text.replace("\u200b", "")).strip()


def said(at) -> str:
    bits = [m.value for m in at.main.markdown] + [c.value for c in at.main.caption]
    return plain(" ".join(bits))


def rows(at) -> list:
    """My schedule's booking rows (each a button that opens Details)."""
    return [b for b in at.main.button if str(b.key or "").startswith("evb-")]


def merged(snap) -> pd.DataFrame:
    plans = planning.Plans.from_store(store.Store.open("sample"))
    return planning.merge(snap.events, plans.published_only(), snap.staff)


# ---------------------------------------------------------------------------
# a: time off from every source
# ---------------------------------------------------------------------------
def test_a_booking_the_persons_away_mark_names_counts_as_time_off():
    """Not only Roundup's own time off: the away mark (the ski sheet's or Outlook's OFF) counts as approved."""
    lesson = {"start": pd.Timestamp("2026-12-17 13:00"), "end": pd.Timestamp("2026-12-17 15:00"), "all_day": False,
              "away": ["ash-sample"]}
    assert my.away_from(lesson, {}, "ash-sample") == "approved"
    assert my.away_from(lesson, {}, "someone-else") == ""
    assert my.away_from({**lesson, "away": []}, {}, "ash-sample") == ""


def test_a_lesson_during_the_sheets_time_off_asks_nothing_on_my_schedule(monkeypatch, time_off):
    row, lesson, sid = time_off
    at = open_as(monkeypatch, "my", STAFF, {"day": SKI_MON.isoformat()}, view_person=sid, my_span=my.DAY)
    assert errors(at) == []
    [card] = [b for b in rows(at) if row["initials"] in b.label and "1:00" in b.label]
    key = card.key[-12:]
    assert not [b for b in at.main.button if str(b.key or "").startswith("my-a-") and key in b.key]
    assert "Time off: a program manager will find cover." in said(at)


# ---------------------------------------------------------------------------
# b: a picker that never guesses
# ---------------------------------------------------------------------------
def shared_first_name(snap) -> tuple[str, list[str]]:
    staff = snap.staff[snap.staff["role"] != "volunteer"]
    first = staff["name"].str.split().str[0]
    name = next(n for n, k in Counter(first).items() if k > 1)
    return name, sorted(staff.loc[first == name, "staff_id"])


def test_typed_words_match_in_any_order_and_case():
    names = {"a": "Rowan B. · Instructor · Recreation", "b": "Rowan C. · Instructor · Equestrian", "c": "Sky L."}
    full = {"a": "Rowan Birch", "b": "Rowan Cedar", "c": "Sky Larch"}
    assert my.typed_matches(names, "rowan", full) == ["a", "b"]
    assert my.typed_matches(names, "cedar ROWAN", full) == ["b"]
    assert my.typed_matches(names, "nobody", full) == []


def test_a_name_typed_and_enter_opens_nobody_and_lists_who_matches(monkeypatch, mine):
    name, ids = shared_first_name(mine)
    at = open_as(monkeypatch, "my", PM, my_person=name)
    assert errors(at) == []
    assert not rows(at)                                     # nobody opened, so no bookings
    assert not any("'s schedule ·" in h for h in h1s(at))  # and no one's name on the title
    matches = sorted(str(b.key)[len("my_person_match_"):] for b in at.main.button
                     if str(b.key or "").startswith("my_person_match_"))
    assert matches == ids
    assert f"2 people match “{name}”" in said(at)
    # (AppTest can't click with a typed value in the picker: it looks the value up among the choices. The match's
    # callback sets the picker to that person, as picking them from the list does.)
    at.session_state["my_person"] = ids[0]
    at.run()
    assert any("'s schedule ·" in plain(h) for h in h1s(at))


def test_a_person_in_the_address_still_opens(monkeypatch, mine):
    _name, ids = shared_first_name(mine)
    at = open_as(monkeypatch, "my", PM, query={"person": ids[1], "day": "2026-12-17", "span": "day"})
    assert errors(at) == []
    assert at.session_state["my_person"] == ids[1]


# ---------------------------------------------------------------------------
# c: no tiles; a conflict on its row
# ---------------------------------------------------------------------------
def test_no_tiles_and_a_conflict_says_so_on_its_row(monkeypatch, mine):
    evs = merged(mine)
    plans = planning.Plans.from_store(store.Store.open("sample"))
    hits = rules.run_all_checks(evs, mine.staff, mine.resources, mine.window, plans=plans)
    hits = hits[(hits["severity"] == "conflict") & ~hits["rule_id"].isin(rules.STAFF_RULES)]
    by_id = evs.set_index("event_id")
    first, last = NOW.date(), NOW.date() + timedelta(days=13)
    sid = next(s for h in hits.to_dict("records") for i in h["event_ids"] if i in by_id.index
               and first <= by_id.loc[i, "start"].date() <= last for s in by_id.loc[i, "staff"]
               if s in set(mine.staff.loc[mine.staff["role"] != "volunteer", "staff_id"]))
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    assert errors(at) == []
    assert not at.metric
    assert "Conflicts and checks" not in said(at)
    assert "⚠︎ Conflict:" in said(at)
    assert any("-snk-" in str(b.key) for b in rows(at))   # its row dashed, as the Calendar draws a conflict


# ---------------------------------------------------------------------------
# d: own rows in words
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("title", ["supervisor AM/PM", "PC ALL -"])
def test_own_rows_read_in_words(monkeypatch, mine, title):
    e = mine.events
    found = e[e["title"].str.contains(title, regex=False) & (e["start"].dt.date >= NOW.date())
              & (e["start"].dt.date <= NOW.date() + timedelta(days=13))]
    sid = next(s for staff in found["staff"] for s in staff)
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    assert errors(at) == []
    labels = [plain(b.label) for b in rows(at)]
    assert labels
    for label in labels:
        assert "supervisor AM/PM" not in label and "PC ALL" not in label, label
        assert codes_in(label, [str(x) for x in mine.staff["name"]]) == [], label
    if "supervisor" in title:
        assert any("Supervisor, morning and afternoon" in label for label in labels)


def test_time_off_reads_time_off_never_the_sheets_words():
    ctx = context(fresh(), STAFF, "pat-ember", evs=events(ev("Pat Ember OFF", start="2026-12-17 00:00",
                                                             end="2026-12-18 00:00", event_type="time off",
                                                             staff=["pat-ember"], event_id="off")))
    [row] = ctx.snap.events.to_dict("records")
    assert my.own_title(row, ctx) == "Time off"


# ---------------------------------------------------------------------------
# e: closed days
# ---------------------------------------------------------------------------
def test_christmas_reads_closed_on_my_schedule_and_someones(monkeypatch, mine):
    sid = sorted(mine.staff.loc[mine.staff["role"] != "volunteer", "staff_id"])[0]
    own = open_as(monkeypatch, "my", STAFF, view_person=sid)
    assert errors(own) == []
    assert "Closed: Christmas Day" in said(own)
    theirs = open_as(monkeypatch, "my", PM, query={"person": sid, "day": "2026-12-21", "span": "week"})
    assert errors(theirs) == []
    assert "Closed: Christmas Day" in said(theirs)


# ---------------------------------------------------------------------------
# f: the usual week once, in words
# ---------------------------------------------------------------------------
def test_the_usual_week_in_words():
    t = lambda hhmm: time.fromisoformat(hhmm)  # noqa: E731
    morning, afternoon = C.AVAILABILITY_PARTS["Morning"], C.AVAILABILITY_PARTS["Afternoon"]
    spans = {d: [(t(morning[0]), t(morning[1]))] for d in range(5)}
    for d in (0, 2, 4):
        spans[d] = [(t(morning[0]), t(afternoon[1]))]
    assert ma.usual_words(spans) == "weekday mornings; Mon, Wed and Fri afternoons"
    assert ma.usual_words({5: [(t("09:00"), t("15:00"))], 6: [(t("09:00"), t("15:00"))]}) == \
        "weekends 9:00 AM–3:00 PM"


def test_my_availability_says_the_usual_week_once_and_names_no_page(monkeypatch, mine):
    staff = mine.staff[mine.staff["role"] != "volunteer"]
    sid = sorted(staff["staff_id"])[0]
    at = open_as(monkeypatch, "my-availability", STAFF, view_person=sid)
    assert errors(at) == []
    assert sum("rb-usual" in m.value for m in at.main.markdown) == 1
    assert "on Team availability" not in said(at)
    assert ma.APPROVES in said(at)
    assert "A program manager approves it." in ma.APPROVES


# ---------------------------------------------------------------------------
# g: the side column
# ---------------------------------------------------------------------------
def test_no_empty_waiting_heading_and_the_calendar_file_beside_the_days(monkeypatch, mine):
    evs = merged(mine)
    staff = mine.staff[mine.staff["role"] != "volunteer"]
    sid = next(s for s in sorted(staff["staff_id"]) if planning.on_mask(evs, s).any())
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    assert errors(at) == []
    assert "Waiting for approval" not in said(at)
    [side] = [c for c in at.main.columns if any(getattr(e, "key", None) == "my_ics" for e in _walk(c))] or [None]
    assert side is not None, "the calendar file isn't in a column beside the days"


def _walk(node):
    for child in getattr(node, "children", {}).values():
        yield child
        yield from _walk(child)


# ---------------------------------------------------------------------------
# h: a volunteer's Home
# ---------------------------------------------------------------------------
def test_a_volunteers_home_says_the_team_offers_spots(monkeypatch, mine):
    vol = sorted(mine.staff.loc[mine.staff["role"] == "volunteer", "staff_id"])[0]
    at = open_as(monkeypatch, "home", VOL, view_volunteer=vol)
    assert errors(at) == []
    assert volunteer_day.TEAM_OFFERS in said(at)


def test_a_volunteers_own_shifts_never_name_another_volunteer(monkeypatch, mine):
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", True)
    ctx = context(fresh(), VOL, "wren-vale")
    assert volunteer_day.own_eyes(ctx).volunteer_names_ok is False
    assert volunteer_day.own_eyes(ctx).view is ctx.view  # the same person, only the names off


# ---------------------------------------------------------------------------
# i: whole words on a phone or with larger text
# ---------------------------------------------------------------------------
def test_on_a_phone_the_parts_are_whole_words(monkeypatch, mine):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    staff = mine.staff[mine.staff["role"] != "volunteer"]
    sid = sorted(staff["staff_id"])[0]
    at = open_as(monkeypatch, "my-availability", STAFF, view_person=sid)
    assert errors(at) == []
    pills = [p for p in at.main.get("button_group")]
    assert pills, "no row of parts"
    assert not at.main.get("arrow_data_frame") and not [e for e in at.main.get("data_editor")]
    assert ma.parts_as_rows() is True


def test_the_narrow_picker_shows_names_alone(monkeypatch):
    labels = {"a": "Rowan B. · Instructor · Recreation", "b": "Rowan B. · Intern · Equestrian", "c": "Sky L. · Lead"}
    monkeypatch.setattr(ui, "is_phone", lambda: False)
    monkeypatch.setattr(ui, "text_scale", lambda: 1.0)
    assert my.narrow_labels(labels) == labels
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    assert my.narrow_labels(labels) == {"a": labels["a"], "b": labels["b"], "c": "Sky L."}


def test_a_staff_members_home_says_time_off_and_the_supervisor_halves_in_words(mine, monkeypatch):
    """Wave 22 lead (the leader's walk): a staff member's own Home read the ski sheet's "Alpine Powder OFF" and
    "supervisor AM/PM" where My schedule said "Time off" and "Supervisor, morning and afternoon"."""
    sid = next(s for s, n in zip(mine.staff["staff_id"], mine.staff["name"]) if n == "Alpine Powder")
    at = open_as(monkeypatch, "home", STAFF, {"day": "2026-12-14"}, view_person=sid)
    assert errors(at) == []
    labels = [plain(b.label) for b in at.main.button if str(b.key or "").startswith("evb-")]
    assert any("Time off" in label for label in labels), labels
    assert not [label for label in labels if " OFF" in label or "supervisor AM" in label], labels
    assert my.supervisor_words("Ski & Snowboard shift · supervisor AM/PM · Alpine P.") == (
        "Ski & Snowboard shift · Supervisor, morning and afternoon · Alpine P.")
    assert my.supervisor_words("Lift supervisor AMP check") == "Lift supervisor AMP check"
    # To do says them too, and a code Roundup doesn't know never leads a row ("PC ALL - Winter Club gear check").
    from roundup import todo
    assert todo._named({"title": "Ski & Snowboard shift · supervisor AM/PM"}) == (
        "Ski & Snowboard shift · Supervisor, morning and afternoon")
    assert todo._named({"title": "PC ALL - Winter Club gear check"}) == "Winter Club gear check"
    rows = [plain(m.value) for m in at.main.markdown if "rb-todo" in str(m.value)]
    assert not [r for r in rows if "supervisor AM" in r or "PC ALL" in r], rows
