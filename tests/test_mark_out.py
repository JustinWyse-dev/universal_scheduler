"""Details' "Mark … out" (improvement plan W4-E): to a role that assigns (program managers and Leadership), each
person on staff on a booking still to come gets a link that opens Someone called out (views/callout.py) on them and
the booking's day, to mark them out of every shift then at once and find who could cover each. Never for a volunteer
(the volunteer team covers their spots), someone not on the staff list, a booking that has ended or was cancelled,
time off, a day's banner or a meeting, and never to a role that doesn't assign.

Invented data only: invented people and bookings, and the committed sample (searched for what a test needs, never
named here), with the clock pinned to 7 AM on Wednesday, December 16, 2026."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from urllib.parse import parse_qs

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, people, rules, store, ui
from roundup.views import callout

from .conftest import ev, person, staff_df
from .test_pages import RUNNER, errors

NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday, before the day's first lesson
TODAY = NOW.date()
PM, LEAD, STAFF, VOL, VT = "Program manager", "Leadership", "Staff member", "Volunteer", "Volunteer team"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)   # never the real time of day
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)


# ---------------------------------------------------------------------------
# Who Details offers it for (ui.mark_out_ids)
# ---------------------------------------------------------------------------
def _ctx(assigns: bool = True) -> SimpleNamespace:
    """What mark_out_ids reads of the page's Context: the right to assign, the staff list (Pat and Sky on staff,
    Wren a volunteer) and the clock (real mode, so today is Utah's, pinned above)."""
    crew = staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False))
    return SimpleNamespace(can=lambda right: assigns and right == "assignments", volunteer_ids={"wren-vale"},
                           snap=SimpleNamespace(mode="real", staff=crew), default_day=TODAY)


@pytest.fixture
def callout_page(monkeypatch):
    monkeypatch.setitem(ui.PAGES, "callout", object())


THU = "2026-12-17"


def test_each_person_on_staff_once_never_a_volunteer_or_someone_not_on_the_list(callout_page):
    lesson = ev(start=f"{THU} 09:00", end=f"{THU} 11:00",
                staff=["pat-ember", "wren-vale", "sky-larch", "pat-ember", "gone-person"])
    assert ui.mark_out_ids(_ctx(), lesson) == ["pat-ember", "sky-larch"]
    # Under way now: there is still the rest of it to miss.
    assert ui.mark_out_ids(_ctx(), ev(start=f"{TODAY} 06:00", end=f"{TODAY} 09:00", staff=["pat-ember"])) == [
        "pat-ember"]


@pytest.mark.parametrize("change", [
    {"end": f"{TODAY} 07:00", "start": f"{TODAY} 06:00"},       # over at 7 AM: nothing left to miss
    {"start": "2026-12-15 09:00", "end": "2026-12-15 11:00"},  # yesterday
    {"status": "cancelled"},
    {"event_type": "meeting"},
    {"event_type": "time off"},
    {"event_type": "banner"},
    {"staff": ["wren-vale"]},                                   # a volunteer only
    {"staff": []},
])
def test_nothing_to_mark_out(callout_page, change):
    lesson = {**ev(start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"]), **change}
    assert ui.mark_out_ids(_ctx(), lesson) == []


def test_only_for_a_role_that_assigns_and_only_with_the_page_there(monkeypatch):
    lesson = ev(start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"])
    monkeypatch.delitem(ui.PAGES, "callout", raising=False)
    assert ui.mark_out_ids(_ctx(), lesson) == []  # no page to open (a test that draws Details alone)
    monkeypatch.setitem(ui.PAGES, "callout", object())
    assert ui.mark_out_ids(_ctx(assigns=False), lesson) == []
    assert ui.mark_out_ids(_ctx(), lesson) == ["pat-ember"]


# ---------------------------------------------------------------------------
# In Details, and where the link goes
# ---------------------------------------------------------------------------
def _visit(monkeypatch, role: str, page: str = "home", query: dict | None = None, **state) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    for k, v in (query or {}).items():
        at.query_params[k] = v
    at.run()
    assert errors(at) == [], role
    return at


def _taught_alone(sample_snapshot, upcoming: bool = True) -> tuple[dict, str]:
    """A sample program booking taught by one person on staff (no volunteers on it), that Roundup's own plans leave
    alone (no assignment and no answer on it), still to come (or, `upcoming=False`, over before now)."""
    snap = sample_snapshot
    vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"])
    listed = set(snap.staff.loc[snap.staff["role"] != "volunteer", "staff_id"])
    db = store.Store.open("sample")
    touched = {str(x) for t in ("assignments", "confirmations", "shift_offers") for x in db.rows(t).get("event_id", [])}
    act = rules.active(snap.events)
    act = act[act["event_type"].isin(C.PROGRAM_EVENT_TYPES) & (act["source"] == "outlook")
              & ~act["event_id"].astype(str).isin(touched)]
    act = act[act["start"] >= pd.Timestamp(NOW)] if upcoming else act[act["end"] <= pd.Timestamp(NOW)]
    for row in act.sort_values(["start", "title"]).to_dict("records"):
        on = list(dict.fromkeys(row["staff"] or []))
        if len(on) == 1 and on[0] in listed and on[0] not in vols:
            return row, on[0]
    pytest.skip("No booking in the sample taught by one person on staff alone")


def _mark_links(at: AppTest) -> list:
    return [pl.proto for pl in at.get("page_link") if str(pl.proto.label).startswith("Mark ")]


@pytest.mark.parametrize("role", [PM, LEAD])
def test_details_offers_mark_them_out_to_a_role_that_assigns(monkeypatch, sample_snapshot, role):
    row, sid = _taught_alone(sample_snapshot)
    opened = {"_rb_dialog": {"ids": [row["event_id"]], "page": "home", "heading": ""}}
    at = _visit(monkeypatch, role, **opened)
    [link] = _mark_links(at)
    name = people.short_name(sample_snapshot.staff.set_index("staff_id").loc[sid, "name"])
    assert link.label == f"Mark {name} out" and link.page == "callout"
    assert link.icon == ":material/person_off:" and not link.help  # Streamlit draws a link with help twice
    assert parse_qs(link.query_string) == {"person": [sid], "day": [pd.Timestamp(row["start"]).date().isoformat()]}
    # The link opens Someone called out on them and that day.
    page = _visit(monkeypatch, role, page="callout", query={k: v[0] for k, v in parse_qs(link.query_string).items()})
    assert page.session_state[callout.WHO] == sid
    assert page.session_state[callout.FROM] == pd.Timestamp(row["start"]).date()
    assert next(s for s in page.selectbox if s.label == "Who called out").value == sid


@pytest.mark.parametrize("role", [STAFF, VOL, VT])
def test_never_for_a_role_that_does_not_assign(monkeypatch, sample_snapshot, role):
    row, sid = _taught_alone(sample_snapshot)
    opened = {"_rb_dialog": {"ids": [row["event_id"]], "page": "home", "heading": ""}}
    at = _visit(monkeypatch, role, **({"view_person": sid} if role == STAFF else {}), **opened)
    assert at.get("dialog") and _mark_links(at) == []


def test_never_for_a_booking_that_is_over(monkeypatch, sample_snapshot):
    row, _ = _taught_alone(sample_snapshot, upcoming=False)
    opened = {"_rb_dialog": {"ids": [row["event_id"]], "page": "home", "heading": ""}}
    at = _visit(monkeypatch, PM, **opened)
    assert at.get("dialog") and _mark_links(at) == []


def test_the_links_sit_side_by_side_and_never_name_a_day_before_today(monkeypatch, callout_page):
    """One link per person, in one box (side by side for two or more); a booking that began before today and runs
    on (a camp, a lodge stay) opens Someone called out on today."""
    import contextlib
    links, boxes = [], []
    monkeypatch.setattr(ui.st, "page_link", lambda page, **kw: links.append(kw))
    monkeypatch.setattr(ui.st, "container", lambda **kw: boxes.append(kw) or contextlib.nullcontext())
    ctx = _ctx()
    ctx.staff_name = {"pat-ember": "Pat Ember", "sky-larch": "Sky Larch"}.get
    ui._mark_out_links(ctx, ev(start="2026-12-14 09:00", end=f"{THU} 17:00", staff=["pat-ember", "sky-larch"],
                               event_id="camp"), "home")
    assert [(k["label"], k["query_params"]) for k in links] == [
        ("Mark Pat E. out", {"person": "pat-ember", "day": TODAY.isoformat()}),
        ("Mark Sky L. out", {"person": "sky-larch", "day": TODAY.isoformat()})]
    assert len(boxes) == 1 and boxes[0]["horizontal"] is True and boxes[0]["key"].startswith("rb_markout_")
    links.clear()
    ui._mark_out_links(ctx, ev(start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"]), "home")
    assert [k["query_params"]["day"] for k in links] == [THU] and boxes[-1]["horizontal"] is False
    links.clear()
    ui._mark_out_links(ctx, ev(start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["wren-vale"]), "home")
    assert links == [] and len(boxes) == 2  # nobody to mark out: no box at all
