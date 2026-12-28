"""roundup/views/day_panel.py: one staff member's day and everyone working that day, for the roles that plan.
Invented data only.

Only a role that plans sees a panel; a volunteer is never a row or a name; time off is "Time off", never the entry's
own words or a reason; every booking opens in Details; the hours across the top never run into each other."""
from __future__ import annotations

import html
import json
import pathlib
import re
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from .conftest import ev, events, person, staff_df
from roundup import config as C
from roundup import planning, rules, ui
from roundup.store import Store
from roundup.views import day_panel, my_schedule

PM, LEAD, STAFF, VOL = "Program manager", "Leadership", "Staff member", "Volunteer"
DAY = date(2026, 12, 9)
D = "2026-12-09"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def _staff():
    return staff_df(person("pat", name="Pat Example"), person("kim", name="Kim Invented"),
                    person("lee", name="Lee Sample"), person("val", role="volunteer", name="Val Helper", hourly=False))


def _events():
    """Pat's morning group (a volunteer helps), Kim's afternoon group, Lee's morning off (its entry names a reason)
    and Lee's noon group."""
    return events(
        ev("AR - Morning Group", start=f"{D} 09:00", end=f"{D} 11:00", staff=["pat", "val"], event_id="morning"),
        ev("AR - Afternoon Group", start=f"{D} 13:00", end=f"{D} 14:30", staff=["kim"], event_id="afternoon"),
        ev("Lee Sample OFF (dentist)", start=f"{D} 08:00", end=f"{D} 10:00", event_type="time off", staff=["lee"],
           event_id="off"),
        ev("AR - Noon Group", start=f"{D} 12:00", end=f"{D} 13:00", staff=["lee"], event_id="noon"))


def _ctx(role: str, staff_id: str = "", violations: pd.DataFrame | None = None) -> ui.Context:
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    plans = planning.Plans.from_store(db)
    staff = _staff()
    snap = SimpleNamespace(events=planning.merge(_events(), plans, staff), staff=staff, mode="sample",
                           window=(None, None))
    names = dict(zip(staff["staff_id"], staff["name"]))
    view = ui.View(role=role, staff_id=staff_id, staff_name=names.get(staff_id, ""), departments=[])
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS) if violations is None
                      else violations, attention=pd.DataFrame(), view=view, default_day=DAY, store=db, plans=plans)


def _text(markup: str) -> str:
    """What a person reads: tags out, entities and the no-break characters turned back into plain spaces."""
    return html.unescape(re.sub(r"<[^>]+>", " ", markup)).replace("\u00a0", " ").replace("\u2060", "")


def _opens(markup: str) -> list[list[str]]:
    return [json.loads(html.unescape(p))["ids"] for p in re.findall(r'data-rb-open="([^"]*)"', markup)]


NINE = (pd.Timestamp(f"{D} 09:00"), pd.Timestamp(f"{D} 09:30"), "Ski lesson · Z.Z.")


def test_a_planner_sees_their_day_with_time_off_never_its_entry_or_reason():
    for role in (PM, LEAD):
        markup = day_panel.person_html(_ctx(role), "lee", DAY, proposed=NINE)
        words = _text(markup)
        assert "This booking" in words and "Ski lesson · Z.Z." in words
        assert "On time off then" in words
        assert f"Time off, {rules.fmt_range(pd.Timestamp(f'{D} 08:00'), pd.Timestamp(f'{D} 10:00'))}" in words
        assert "Archery · Noon Group" in words and "No usual hours on file" in words  # its program in words
        assert "dentist" not in markup and "OFF" not in markup


def test_every_booking_on_it_opens_in_details():
    ctx = _ctx(PM)
    person = day_panel.person_html(ctx, "pat", DAY)
    assert ["morning"] in _opens(person)
    team, n = day_panel.team_html(ctx, DAY)
    opened = {i for ids in _opens(team) for i in ids}
    assert {"morning", "afternoon", "noon"} <= opened and "off" not in opened  # time off is never a booking
    assert n == (17 - 8) * 4  # the working day, in quarter hours


def test_volunteers_are_never_a_row_or_a_name():
    ctx = _ctx(PM)
    assert "val" not in day_panel.team_ids(ctx, DAY)
    assert "val" not in day_panel.team_ids(ctx, DAY, highlight="val")
    assert day_panel.person_html(ctx, "val", DAY) == ""
    team, _ = day_panel.team_html(ctx, DAY, highlight="val", proposed=NINE)
    assert "Picked" not in _text(team)  # a volunteer picked is left out, not drawn as the one picked
    person = day_panel.person_html(ctx, "pat", DAY, proposed=NINE)
    for markup in (team, person):
        assert "Val" not in html.unescape(markup)


def test_a_role_that_doesnt_plan_gets_nothing():
    for role in (STAFF, VOL, C.DISPLAY_ROLE):
        ctx = _ctx(role, "pat" if role == STAFF else "")
        assert day_panel.person_html(ctx, "pat", DAY, proposed=NINE) == ""  # not even their own
        assert day_panel.person_html(ctx, "lee", DAY) == ""
        assert day_panel.team_html(ctx, DAY, proposed=NINE) == ("", 0)


def test_everyone_that_day_with_the_one_picked_first():
    ctx = _ctx(PM)
    assert day_panel.team_ids(ctx, DAY, highlight="kim") == ["kim", "lee", "pat"]
    team, _ = day_panel.team_html(ctx, DAY, highlight="kim", proposed=NINE)
    words = _text(team)
    assert "Everyone shown" in words and "2 of 3 busy then" in words  # Pat teaching, Lee on time off
    assert words.index("Kim Invented") < words.index("Lee Sample") < words.index("Pat Example")
    assert "Picked" in words
    assert 'aria-label="Lee Sample: Time off, ' in html.unescape(team).replace("\u00a0", " ").replace("\u2060", "")
    all_free, _ = day_panel.team_html(ctx, DAY, proposed=(pd.Timestamp(f"{D} 15:00"), pd.Timestamp(f"{D} 16:00")))
    assert "All free then" in _text(all_free)


def test_a_bar_carries_no_words_of_its_own():
    """A booking's bar on the team grid is a button with its words for a screen reader and on hover; its mark is a
    data attribute the CSS shows only while the bar can hold it whole, so nothing in a bar is ever cut."""
    key = "c1"
    hit = pd.DataFrame([{"key": key, "rule_id": "staff_double_booking", "rule": "Double-booked", "date": DAY,
                         "event_ids": ("afternoon",), "subject": "Kim Invented", "message": "m", "recommendation": "r",
                         "request_only": False, "severity": "conflict", "approved_by": "", "review_state": "",
                         "review_note": "", "reviewed_by": "", "reviewed_at": ""}], columns=rules.VIOLATION_COLUMNS)
    ctx = _ctx(PM, violations=hit)
    team, _ = day_panel.team_html(ctx, DAY)
    bars = re.findall(r'<button type="button" class="rb-dp-bar[^"]*"[^>]*>(.*?)</button>', team)
    assert bars and all(b == "" for b in bars)
    assert re.search(r'data-mark="⚠︎" aria-label="Archery · Afternoon Group, [^"]*Conflict"', html.unescape(team))
    assert day_panel.bar_mark(ctx, next(b for r in day_panel.assistant.day_rows(
        ctx.snap.events, ctx.snap.staff, ctx.plans, DAY, ["kim"]) for b in r.blocks)) == "⚠︎"


def test_the_hours_across_the_top_never_run_into_each_other():
    """At the narrowest box that labels every k hours, each label still has its room: the names column takes its
    share (from LAB_REM to LAB_MAX), and k hours of what is left hold LABEL_REM."""
    for hours in range(1, 25):
        widths = [day_panel.room_for(hours, k) for k in day_panel.EVERY if k <= hours]
        assert widths == sorted(widths)  # labels closer together need a wider box
        for k in (k for k in day_panel.EVERY if k <= hours):
            box = day_panel.room_for(hours, k)
            names = min(max(day_panel.LAB_REM, day_panel.LAB_SHARE * box), day_panel.LAB_MAX)
            assert (box - names) * k / hours >= day_panel.LABEL_REM - 1e-9
        for i in range(hours):
            for k in day_panel.ruler_every(i, hours):
                assert k == 0 and i == 0 or (i % k == 0 and i + k <= hours)  # a whole label's room, on the grid
    ruler = day_panel._ruler(8, 17, 3)
    assert re.findall(r">(\d+ [AP]M)<", ruler) == [day_panel._hour(h) for h in range(8, 17)]
    for c, ends in re.findall(r'style="--c:(\d+)((?:;--e\d+:\d+)*)"', ruler):
        assert all(int(c) < int(e) <= 9 * 4 + 2 for e in re.findall(r":(\d+)", ends))
    css = day_panel._cols_css(36)
    assert "repeat(36, minmax(0, 1fr))" in css  # the grid fills its box: nothing hides off its side
    assert css.count("@container rb-dp (min-width:") == len([k for k in day_panel.EVERY if k <= 9]) + 1
    # The first hour's label too only where it has its room (a phone with extra-large text, the box under a name in
    # a pop-up): narrower, it would run past the grid and the box would scroll sideways.
    first = f"@container rb-dp (min-width: {day_panel.FIRST_ONLY}rem) {{ .rb-dp-grid.rb-dp-n36 .rb-dp-k0 {{"
    assert first in css and css.count(".rb-dp-k0 {") == 1
    assert day_panel.FIRST_ONLY == day_panel.LAB_REM + day_panel.LABEL_REM
    assert all(day_panel.FIRST_ONLY <= day_panel.room_for(h, k) for h in range(1, 25) for k in day_panel.EVERY
               if k <= h)


def test_links_to_their_day_and_week_on_my_schedule():
    found = day_panel.links("pat", DAY)
    assert found == [("Their day", {"person": "pat", "day": "2026-12-09", "span": "day"}, ":material/event:"),
                     ("Their week", {"person": "pat", "day": "2026-12-09", "span": "week"}, ":material/date_range:")]
    assert {q["span"] for _, q, _ in found} == set(my_schedule.SPAN_SLUGS)


def _panel_app():
    """Both panels drawn in a page, for a program manager (AppTest)."""
    from datetime import date as _date
    from types import SimpleNamespace as _NS

    import pandas as _pd

    from tests.conftest import ev as _ev
    from tests.conftest import events as _events
    from tests.conftest import person as _person
    from tests.conftest import staff_df as _staff_df
    from roundup import config as _C
    from roundup import planning as _planning
    from roundup import rules as _rules
    from roundup import ui as _ui
    from roundup.store import Store as _Store
    from roundup.views import day_panel as _dp

    day = _date(2026, 12, 9)
    staff = _staff_df(_person("pat", name="Pat Example"), _person("kim", name="Kim Invented"))
    evs = _events(_ev("AR - Morning Group", start="2026-12-09 09:00", end="2026-12-09 11:00", staff=["pat"]),
                  _ev("AR - Afternoon Group", start="2026-12-09 13:00", end="2026-12-09 14:30", staff=["kim"]))
    db = _Store.open("sample", seed=_C.ROOT / "does-not-exist.json")
    plans = _planning.Plans.from_store(db)
    snap = _NS(events=_planning.merge(evs, plans, staff), staff=staff, mode="sample", window=(None, None))
    ctx = _ui.Context(snap=snap, violations=_pd.DataFrame(columns=_rules.VIOLATION_COLUMNS), attention=_pd.DataFrame(),
                      view=_ui.View(role="Program manager", staff_id="", staff_name="", departments=[]),
                      default_day=day, store=db, plans=plans)
    nine = (_pd.Timestamp("2026-12-09 09:30"), _pd.Timestamp("2026-12-09 10:00"))
    _dp.person_panel(ctx, "pat", day, proposed=nine, key="t")
    _dp.team_panel(ctx, day, highlight="kim", proposed=nine, key="t")


def test_both_panels_draw_in_a_page(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(ui, "PAGES", {})  # no page menu here (another test's app run may have filled it)
    at = AppTest.from_function(_panel_app, default_timeout=60).run()
    assert not at.exception
    shown = " ".join(_text(m.value) for m in at.markdown)
    # The booking it clashes with is named in words, as everywhere a booking is named ("AR - Morning Group").
    assert "This booking" in shown and "Busy then: Archery · Morning Group" in shown and "AR - " not in shown
    assert "2 of 41 hours this week" in shown or "2 of 41 hours in the week of" in shown
    assert "Everyone shown" in shown and "1 of 2 busy then" in shown
    assert "Light band: usual hours." in shown


def test_every_page_that_opens_details_hands_on_a_click_in_a_persons_day():
    """A person's day (person_panel, team_panel) is drawn in the Assign pop-up, which Details opens on any page, and
    under a name in Open needs and Someone called out: its bookings and names are buttons that open Details only
    through ui.board_clicks, so every page that opens Details calls it once, before ui.show_details. A staff
    member's and a volunteer's own Home open no one else's day and no Assign pop-up."""
    views = pathlib.Path(day_panel.__file__).parent
    own_homes = {"my_day.py", "volunteer_day.py"}
    def calls(name: str, text: str) -> bool:  # a call in the code, not a word in a docstring
        return re.search(rf"^\s+(?:\w+ = )?ui\.{name}\(", text, re.M) is not None
    missing = [f.name for f in sorted(views.glob("*.py")) if f.name not in own_homes
               and calls("show_details", text := f.read_text(encoding="utf-8")) and "\ndef render(" in text
               and not calls("board_clicks", text)]
    assert missing == []
    assert calls("show_details", (views / "callout.py").read_text(encoding="utf-8"))


def test_the_grid_box_takes_more_classes_and_keeps_its_own():
    """The Team day (views/team_day.py) draws on the same grid with classes of its own on the box; every other panel's
    box is as before."""
    plain = day_panel._grid(36, 2, "Pat's day", "<i></i>")
    assert plain.startswith('<div class="rb-dp-box" role="region" aria-label="Pat&#x27;s day">')
    extra = day_panel._grid(36, 2, "Team", "", "rb-td-box rb-td-scroll")
    assert extra.startswith('<div class="rb-dp-box rb-td-box rb-td-scroll" role="region"')
