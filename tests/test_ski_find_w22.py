"""Wave 22, ski-find: Ski lessons opens on the viewer's next lesson and says lesson types in words, each day that
needs an instructor opens that day, an instructor's own cards never name them, and a planner gets "Find someone"
while the page still writes nothing; Who could cover's Call list says "Call first, then add them to the ski sheet's
grid" as Assign's check does, and an empty list isn't drawn; AUD-01 and AUD-02 are quiet checks; Find names rooms,
van trips and twins in words and tells staff and volunteers plainly what it searches.

Sample mode only (data/raw/ pointed at an empty folder). Names are the sample's own or invented here; nothing real.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from roundup import catalog, data, skicover, skidays, ui
from roundup import config as C
from roundup import store as rstore
from roundup.views import search as find_page
from roundup.views import ski_audit, ski_cover
from roundup.views import ski_instructor as page

from .conftest import ev, events, person, resources_df, staff_df

MON = date(2026, 12, 7)
NOW = datetime(2026, 12, 7, 7, 0)
GLEN = "glen-glissade"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", "")


def _plain(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\u00a0", " ").replace("\u2060", "")
    return re.sub(r"\s+", " ", text).strip()


def _ski_page(monkeypatch, tmp_path, role=None, query=None):
    from tests import test_ski_instructor as t
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    return t.open_page(monkeypatch, tmp_path, role=role, query=query)


def _flat(node) -> list:
    """The page's main area in the order a person reads it: each element once."""
    out = []
    for child in getattr(node, "children", {}).values():
        if getattr(child, "children", None):
            out += _flat(child)
        else:
            out.append(child)
    return out


# a. The next lesson first, on a phone's first screen
def test_a_phone_opens_on_their_next_lesson_before_the_days_that_need_an_instructor(monkeypatch, tmp_path):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = _ski_page(monkeypatch, tmp_path, query={"me": GLEN})
    from tests.test_ski_instructor import errors
    assert errors(at) == []
    order = _flat(at.main)
    nxt = next(i for i, e in enumerate(order) if "rb-skii-next" in str(getattr(e, "value", "")))
    first_day = next(i for i, e in enumerate(order) if str(getattr(e, "key", "") or "").startswith("rb_skii_day_"))
    assert nxt < first_day
    card = order[nxt].value
    # The time and the type in one block that wraps between words (a flex row that wraps), the time kept whole.
    head = re.search(r"<div class='rb-skii-head'>(.*?)</div>", card, flags=re.S).group(1)
    assert "rb-skii-time" in head and "lesson" in _plain(head)
    assert "\u00a0" in re.search(r"<span class='rb-skii-time'>(.*?)</span>", head).group(1)  # never split
    css = re.sub(r"\s+", " ", page.CSS)
    assert ".rb-skii-head { display: flex; flex-wrap: wrap;" in css
    assert not re.search(r"overflow-wrap\s*:\s*anywhere|word-break\s*:\s*break-all|(?<![-\w])height\s*:", css)


def test_with_no_lesson_ahead_it_says_so_in_one_line():
    lessons = pd.DataFrame(columns=skidays.COLUMNS)
    assert page.next_lesson(lessons, GLEN, NOW, MON, MON + timedelta(days=13)) is None
    assert page.no_lessons_words() == f"No lessons for you in the next {C.SKI_POSTED_DAYS} days."
    row = {"event_id": "ski:x", "day": MON, "start": pd.Timestamp("2026-12-07 06:00"),
           "end": pd.Timestamp("2026-12-07 06:30"), "staff": [GLEN]}
    over = pd.DataFrame([{**dict.fromkeys(skidays.COLUMNS, ""), **row}])
    assert page.next_lesson(over, GLEN, NOW, MON, MON) is None  # ended before now: not next
    later = pd.DataFrame([{**dict.fromkeys(skidays.COLUMNS, ""), **row, "end": pd.Timestamp("2026-12-07 08:00")}])
    assert page.next_lesson(later, GLEN, NOW, MON, MON)["event_id"] == "ski:x"  # on now: still next


# b. Lesson types in words
def test_type_words_say_a_section_as_the_ski_team_says_it():
    assert skidays.type_words("Single") == skidays.type_words("Priority Booking") == "Private lesson"
    assert skidays.type_words("Session", 3) == "Group lesson · 3 participants"
    assert skidays.type_words("Session", "1") == "Group lesson · 1 participant"
    assert skidays.type_words("Session") == skidays.type_words("Session", "") == "Group lesson"
    assert skidays.type_words("Equipment") == "Equipment lesson"
    assert skidays.type_words("Clinic") == "Clinic" and skidays.type_words("") == ""
    assert skidays.lesson_words({"section": "", "lesson_type": "Snowboard"}) == "Snowboard lesson"
    assert skidays.lesson_words({}) == "Lesson"


# c. No "Single" on Ski lessons; a request says "private lesson"
def test_ski_lessons_never_says_single_and_a_request_says_private_lesson(monkeypatch, tmp_path):
    at = _ski_page(monkeypatch, tmp_path, role="Staff member")
    words = _plain(" ".join(m.value for m in at.main.markdown))
    assert "Private lesson" in words and not re.search(r"\bSingle\b", words)
    assert page.request_words({"day": date(2026, 12, 28), "half": "AM", "resort": "DV", "section": "Single"}) == \
        "Mon Dec 28 · morning · Deer Valley · private lesson"


# d. Each day line opens its day
def test_each_day_that_needs_an_instructor_opens_that_day(monkeypatch, tmp_path):
    at = _ski_page(monkeypatch, tmp_path, query={"me": GLEN})
    days = [b for b in at.main.button if str(b.key or "").startswith("rb_skii_day_")]
    assert len(days) > 3
    pick = days[2]
    want = date.fromisoformat(pick.key.removeprefix("rb_skii_day_"))
    pick.click().run()
    assert at.selectbox(key=page.DAY_KEY).value == want and at.toggle(key=page.MINE_KEY).value is False
    assert at.query_params.get("day") == want.isoformat()


# e. No own name
def test_their_own_card_names_who_else_teaches_never_them():
    row = {"event_id": "ski:x", "start": pd.Timestamp("2026-12-08 13:00"), "end": pd.Timestamp("2026-12-08 15:00"),
           "lesson_type": "Ski", "section": "Single", "resort": "", "initials": "Q.R.",
           "staff": ["pat-ember", "sky-larch"], "instructor": "Pat Ember, Sky Larch", skidays.NEED: ""}
    mine = _plain(page.card_html(row, {"away": []}, me="pat-ember"))
    assert "Pat Ember" not in mine and "Also teaching: Sky Larch" in mine
    alone = _plain(page.card_html({**row, "staff": ["pat-ember"], "instructor": "Pat Ember"}, {"away": []},
                                  me="pat-ember"))
    assert "teaching" not in alone.lower() and "Pat Ember" not in alone
    theirs = _plain(page.card_html(row, {"away": []}))
    assert "Teaching: Pat Ember, Sky Larch" in theirs


# f. A planner's Find someone, and the page writes nothing
def test_a_planner_gets_find_someone_on_the_ski_day_board_and_nothing_is_written(monkeypatch, tmp_path):
    db = rstore.shared_demo_store(day=MON.isoformat())
    before = (db.version(), len(db.rows("audit_log")))
    at = _ski_page(monkeypatch, tmp_path, role="Program manager", query={"day": "2026-12-08"})
    from tests.test_ski_instructor import errors
    assert errors(at) == []
    shown = " ".join(m.value for m in at.main.markdown)
    assert page.FIND in shown and "href='programs?cal=ski&amp;tab=day&amp;day=2026-12-08'" in shown
    assert page.find_link(date(2026, 12, 8)) == "programs?cal=ski&tab=day&day=2026-12-08"
    assert (db.version(), len(db.rows("audit_log"))) == before
    # A staff member gets no such link.
    at = _ski_page(monkeypatch, tmp_path, role="Staff member", query={"day": "2026-12-08"})
    assert page.FIND not in " ".join(m.value for m in at.main.markdown)


# g. The Call list's words, beside the name and in Assign's check; no empty list
def test_a_call_list_row_says_call_first_and_an_empty_list_isnt_drawn(monkeypatch):
    from tests import test_ski_cover as tc
    monkeypatch.setattr(data, "mountain_now", lambda: tc.NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: tc.TODAY)
    ctx = tc._context()
    w = tc.SimpleNamespace(ctx=ctx, ski=skicover.inputs(ctx.snap), events=ctx.snap.events, staff=ctx.snap.staff)
    ev_ = tc._callout(w)
    cover = skicover.cover_lists(ski_cover.spec_of(ctx, ev_), w.events, w.staff, ctx.plans, w.ski)
    person_ = cover.call_list[0]
    row = ski_cover.person_words(person_, ctx.levels, call=True)
    assert skicover.CALL_FIRST in html.unescape(row) and row.count("rb-todo'") == 1
    assert skicover.CALL_FIRST not in ski_cover.person_words(person_, ctx.levels, call=False)
    found = ski_cover.pick_problems(ctx, ev_, person_["staff_id"])
    grid = found[found["message"].str.endswith(skicover.NOT_ON_GRID)]
    assert len(grid) == 1 and grid.iloc[0]["recommendation"] == f"{skicover.CALL_FIRST}."
    # Drawn: each Call list name with its words, and a list with nobody isn't drawn (no "0 people").
    empty = cover._replace(resort_change=[])
    monkeypatch.setattr(ski_cover, "_cover", lambda ctx, spec: empty)
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("ROUNDUP_SKI_COVER", "panel")
    monkeypatch.setenv("ROUNDUP_SKI_EVENT", ev_["event_id"])
    monkeypatch.setenv("ROUNDUP_SKI_BOOKING", "")
    at = AppTest.from_file(tc.SKI_RUNNER, default_timeout=180)
    at.session_state["view_role"] = tc.PM
    at.run()
    heads = [h[0] for h in tc._heads(at.main.markdown)]
    assert ski_cover.LIST_WORDS["resort_change"] not in heads and ski_cover.LIST_WORDS["call_list"] in heads
    text = tc._plain(" ".join(m.value for m in at.main.markdown))
    assert text.count(skicover.CALL_FIRST) == len(empty.call_list) and "· 0 people" not in text
    assert "No one." not in text


# h. AUD-01 and AUD-02 are checks
def test_aud_01_and_02_are_quiet_checks():
    for rid in ("ski_aud_01", "ski_aud_02"):
        assert catalog.rule(rid).severity == "check" and catalog.state(rid)["severity"] == "check"
        assert ski_audit.mark(rid, catalog.state(rid)["severity"])[:2] == ("check", "\u24d8")
    from roundup import rules
    assert not {"ski_aud_01", "ski_aud_02"} & set(rules.CHECKS)  # nothing counts them as conflicts


# i. Find in words
def _team() -> pd.DataFrame:
    return staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"))


def _things() -> pd.DataFrame:
    return resources_df(("BR1", "Board Room", "room"), ("B05", "Bus 05", "vehicle"))


def _week() -> pd.DataFrame:
    return events(
        ev("Weekly planning", start="2026-12-15 13:00", end="2026-12-15 14:00", rooms=["BR1"], event_type="meeting",
           staff=["pat-ember", "sky-larch"], code="", group_name="", event_id="meet"),
        ev("B05- Sample School pickup", start="2026-12-16 08:00", end="2026-12-16 09:00", vehicles=["B05"],
           event_type="vehicle", department="Equipment", status="request", code="", group_name="", event_id="van"),
        ev("PB - Winter Session 1", start="2026-12-16 10:00", end="2026-12-16 11:15", event_type="session",
           staff=["pat-ember"], event_id="pb-session"),
    )


def test_find_says_rooms_van_trips_and_twins_in_words():
    from roundup import search
    today, now = date(2026, 12, 14), datetime(2026, 12, 14, 7, 0)
    twins = {"pb-session": [{"start": pd.Timestamp("2026-12-16 10:30"), "source": "portal"}]}
    finder = search.Finder(_week(), _team(), _things(), search.Viewer("Leadership"), twins=twins)
    [meet] = [r for r in finder.search("planning", today, now=now) if r.kind == "booking"]
    assert "Board Room" in meet.detail and "BR1" not in meet.detail
    [van] = [r for r in finder.search("pickup", today, now=now) if r.kind == "booking"]
    assert van.title == "Bus 05 · Sample School pickup" and van.what == "Vehicle trip"
    assert van.detail.startswith("Requested · ") and "Equipment" not in van.text and "Request ·" not in van.text
    [pb] = [r for r in finder.search("winter session", today, now=now) if r.kind == "booking"]
    assert "Times differ: the calendar says 10:00 AM, Salesforce 10:30 AM" in pb.detail
    assert search.times_differ({"start": pd.Timestamp("2026-12-16 10:00"), "source": "outlook"},
                               [{"start": pd.Timestamp("2026-12-16 10:00"), "source": "portal"}]) == ""
    # A staff member's own results never end with their own name.
    mine = search.Finder(_week(), _team(), _things(), search.Viewer("Staff member", "pat-ember"))
    found = [r for r in mine.search("planning", today, now=now) if r.kind == "booking"]
    assert found and all(not r.detail.endswith("Pat E.") for r in found)
    assert found[0].detail.endswith("Sky L.")


def test_the_page_passes_each_twin_to_find(monkeypatch):
    class Ctx:
        twin_pairs = {"kept": ["sf-1", "gone"]}
        by_id = {"sf-1": {"start": pd.Timestamp("2026-12-16 10:30"), "source": "portal"}}
    assert find_page.twins_of(Ctx()) == {"kept": [{"start": pd.Timestamp("2026-12-16 10:30"), "source": "portal"}]}


@pytest.mark.parametrize("role", ["Staff member", "Volunteer"])
def test_staff_and_volunteers_never_see_check_the_spelling_or_see_whos_free(monkeypatch, role):
    from tests.test_pages import errors, run_page
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 14, 7, 0))
    at = run_page(monkeypatch, "find", role)
    at.text_input(key="find_q").input("qqqzzzx").run()
    assert errors(at) == []
    words = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])
    assert "Nothing matches" in words and "Check the spelling" not in words and "free Saturday" not in words
    assert not [p for p in at.get("page_link") if p.proto.label == "See who's free"]
    assert "You can find" in words  # what Find searches for them, said plainly


# 9. The page settles: everything under the source line is one box that keeps its height while drawn again
def test_ski_lessons_is_one_box_that_keeps_its_height_while_drawn_again(monkeypatch, tmp_path):
    at = _ski_page(monkeypatch, tmp_path, query={"me": GLEN})
    assert page.HOLD.startswith("rb_hold_")  # ui._theme_marker holds a box keyed rb_hold_... at its last height
    boxes = [c for c in at.main.children.values() if getattr(c, "key", None) == page.HOLD]
    assert len(boxes) == 1
    inside = _flat(boxes[0])
    assert any("rb-skii-next" in str(getattr(e, "value", "")) for e in inside)
    assert any(str(getattr(e, "key", "") or "").startswith("rb_skii_day_") for e in inside)
    assert "min-height: 12rem" not in page.CSS  # a fixed room would leave a gap under a short list


# 8. The search icon shows in the focused box on a phone: the focus ring goes round the whole box
def test_finds_focus_ring_goes_round_the_box_and_never_covers_the_search_icon():
    css = re.sub(r"\s+", " ", find_page._CSS)
    assert ".st-key-find_q input:focus-visible {{ outline:none !important; }}".replace("{{", "{").replace("}}", "}") in css
    ring = re.search(r'\.st-key-find_q \[data-testid="stTextInputRootElement"\]:has\(input:focus-visible\) \{([^}]*)\}',
                     css)
    assert ring and "outline:3px solid var(--rb-link)" in ring.group(1)
