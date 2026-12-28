"""Home for program managers and Leadership, day first (views/manager_home.py; the report's main ask, and owner
answers 4a and 4b, Dec 22, 2026): the day's picture before To do, the ski and Equestrian managers on their own
boards, the week strip under the day, the Team day's people with problems first, the Program switcher keeping its
pick, and the order of the day board on a computer and a phone (Home, round 2).

Invented people and bookings only, or the sample (its invented names are never written here: the sample is searched
for what a test needs). The pages run in sample mode with data/raw/ pointed at an empty folder and the clock pinned."""
from __future__ import annotations

import html
import json
import re
from types import SimpleNamespace

import pandas as pd

from roundup import config as C
from roundup import overview, readiness, ui
from roundup.views import center_home, home, manager_home

from .conftest import ev, person, staff_df
from .test_home import LEAD, PM, TODAY, VT, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_manager_home import _board, _ctx, need_bars, switcher
from .test_pages import again, errors, h1s, open_as

WHOLE = manager_home.WHOLE
SKI, EQ = manager_home.SKI, manager_home.EQ


def _md(at) -> list[str]:
    return [str(m.value) for m in at.markdown]


def _first(at, needle: str) -> int:
    """The place of the first markdown on the page holding `needle` (the page's elements in the order drawn)."""
    return next(i for i, text in enumerate(_md(at)) if needle in text)


TODO_HEAD = "<h2 class='rb-h2'>To do</h2>"
TODO_FOLD = "|All of To do ("


def _order(node, out: list[str] | None = None) -> list[str]:
    """Every element on the page in the order drawn, as "type|key|label|markdown": the page's parts top to bottom,
    folds and charts included (markdown alone misses them)."""
    out = [] if out is None else out
    kind = getattr(node, "type", None)
    if kind:
        key, label = getattr(node, "key", None) or "", getattr(node, "label", None) or ""
        out.append(f"{kind}|{key}|{label}|{node.value if kind == 'markdown' else ''}")
    for child in getattr(node, "children", {}).values():
        _order(child, out)
    return out


def _popover_labels(node, out: list[str] | None = None) -> list[str]:
    """The words on every pop-over button under `node` (Help's own included)."""
    out = [] if out is None else out
    if getattr(node, "type", None) == "popover":
        out.append(str(node.proto.popover.label))
    for child in getattr(node, "children", {}).values():
        _popover_labels(child, out)
    return out


def _at(order: list[str], needle: str) -> int:
    return next(i for i, part in enumerate(order) if needle in part)


def _page_links(node) -> list[tuple[str, str]]:
    """Every st.page_link under `node`: (its words, its address's query)."""
    found = []
    if getattr(node, "type", None) == "page_link":
        found.append((node.proto.label, node.proto.query_string))
    for child in getattr(node, "children", {}).values():
        found += _page_links(child)
    return found


def _strip(at) -> list[str]:
    """The week strip's days, as they read (no-break spaces as spaces)."""
    return [b.label.replace(ui.NBSP, " ") for b in at.button if str(b.key or "").startswith(manager_home.WEEK_KEY)]


# ---------------------------------------------------------------------------
# (b) The ski and Equestrian managers land on their own boards
# ---------------------------------------------------------------------------
def test_a_ski_program_manager_lands_on_the_ski_board(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[SKI])
    assert errors(at) == []
    assert at.session_state["home_view"] == manager_home.SKI_BOARD
    assert at.segmented_control(key="home_view").options[0] == manager_home.SKI_BOARD
    text = "\n".join(_md(at))
    assert "rb-halves" in text  # the ski sheet's board
    assert f"**Short today · Wed{ui.NBSP}Dec{ui.NBSP}16:**" in text  # the Short strip, Home's own copy (cp3a #22)
    keys = {str(b.key) for b in at.button}
    assert f"rb_strip_r_ski_home_{TODAY.isoformat()}" in keys and f"rb_strip_r_ski_{TODAY.isoformat()}" not in keys
    # (d) The page's name first, the program in the visible words.
    title = html.unescape(h1s(at)[0])
    assert title.startswith("Home") and "Ski & Snowboard today" in title
    # Under the board, the rest of it on Program schedules, each naming its program and its tab.
    links = dict(_page_links(at.main))
    assert links["Ski & Snowboard on Program schedules"] == "cal=ski&tab=day"
    assert links["Audit"] == "cal=ski&tab=audit"
    # The board can't be filtered: the chip line's counts are buttons that open what they count, never pills.
    keys = {str(b.key) for b in at.button}
    assert any(k.startswith("home_chips_open_") for k in keys)
    assert not [p for p in at.button_group if p.key == "home_chips_pick"]


def test_an_equestrian_manager_and_leadership_picking_equestrian_land_on_the_day_sheet(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[EQ])
    assert errors(at) == []
    assert at.session_state["home_view"] == manager_home.DAY_SHEET
    assert any("rb-daysheet" in m for m in _md(at))
    links = dict(_page_links(at.main))
    assert links["Horses"] == "cal=equestrian&tab=horses" and links["Week"] == "cal=equestrian&tab=week"
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == [] and at.session_state["home_view"] == "By program"
    switcher(at).set_value(EQ).run()
    assert errors(at) == [] and at.session_state["home_view"] == manager_home.DAY_SHEET
    assert any("rb-daysheet" in m for m in _md(at))
    # Another program opens on its Team day, as before.
    other = next(p for p in switcher(at).options
                 if p not in (EQ, SKI, WHOLE) and not p.startswith((EQ, SKI)))
    switcher(at).set_value(other.split(ui.NBSP)[0]).run()
    assert errors(at) == [] and at.session_state["home_view"] == manager_home.TEAM


def test_a_click_on_a_board_opens_details_on_home(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[SKI])
    assert errors(at) == []
    [board] = [m for m in _md(at) if "rb-halves" in m]
    asked = json.loads(html.unescape(re.search(r'data-rb-open="([^"]*)"', board).group(1)))
    # The browser's click on a lesson, handed on by ui.board_clicks (no browser here: its answer stands in).
    monkeypatch.setattr(ui, "_board_component", lambda **kw: SimpleNamespace(open=json.dumps(asked)))
    at.run()
    assert errors(at) == []
    shown = at.session_state["_rb_dialog"]
    assert shown["page"] == home.PAGE and shown["ids"] == asked["ids"]
    # The Short strip's count opens its lessons in Home's Details too.
    monkeypatch.setattr(ui, "_board_component", None)
    at.session_state["_rb_dialog"] = None
    at.button(key=f"rb_strip_r_ski_home_{TODAY.isoformat()}").click().run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["page"] == home.PAGE
    # The Equestrian Day sheet's lessons too.
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[EQ])
    [sheet] = [m for m in _md(at) if "rb-daysheet" in m]
    asked = json.loads(html.unescape(re.search(r'data-rb-open="([^"]*)"', sheet).group(1)))
    monkeypatch.setattr(ui, "_board_component", lambda **kw: SimpleNamespace(open=json.dumps(asked)))
    at.run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["ids"] == asked["ids"]


def test_the_one_place_a_programs_board_comes_first():
    assert manager_home.DEFAULT_PICTURE == {SKI: "Ski board", EQ: "Day sheet"}
    assert manager_home.pictures_for(SKI)[0] == "Ski board" and manager_home.pictures_for(EQ)[0] == "Day sheet"
    assert manager_home.pictures_for("Recreation") == manager_home.PICTURES
    assert manager_home.pictures_for(WHOLE) == manager_home.CENTER_PICTURES
    assert manager_home.default_picture(SKI, PM) == "Ski board"
    assert manager_home.default_picture(SKI, PM, lists=True) == "List"  # "Show schedules as: Lists", a phone


# ---------------------------------------------------------------------------
# (c) Day first
# ---------------------------------------------------------------------------
def test_the_day_comes_before_to_do_for_program_managers_and_leadership(monkeypatch):
    for role, depts, picture in ((PM, ["Recreation"], "rb-dp-grid"), (PM, [SKI], "rb-halves"),
                                 (PM, [EQ], "rb-daysheet")):
        at = open_as(monkeypatch, "home", role, {"day": TODAY.isoformat()}, view_depts=depts)
        assert errors(at) == [], (role, depts)
        order = _order(at.main)
        # The chips, then the day with the week strip under it, then To do, folded one click away (Home, round 2).
        assert (_at(order, "rb-chips-head") < _at(order, picture) < _at(order, f"button|{manager_home.WEEK_KEY}0")
                < _at(order, TODO_FOLD)), (role, depts)
        assert "rb_kpi_0" not in {str(b.key) for b in at.button}  # no tiles: the chips count the day
    # Whole center, where Leadership opens: the chips, the scoreboard, the day By program and the next 14 days under
    # it with the rail beside them, then To do. No week strip (the 14 days look ahead) and no program lines.
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    order = _order(at.main)
    parts = [_at(order, "rb-chips-head"), _at(order, center_home.SCOREBOARD), _at(order, home.DAY_BOX),
             _at(order, ">Next 14 days<"), _at(order, "rb-rail-head"), _at(order, TODO_FOLD)]
    assert parts == sorted(parts), parts
    assert not [b for b in at.button if str(b.key or "").startswith(manager_home.WEEK_KEY)]
    assert not [part for part in order if "rb-plines" in part] and "rb_kpi_0" not in {str(b.key) for b in at.button}
    # The volunteer team (home._team_frame): Urgent spots to offer, its coverage board, then To do, open. No tiles, no
    # timeline or time blocks, no week strip.
    at = open_as(monkeypatch, "home", VT, {"day": TODAY.isoformat()}, home_view="Time blocks")
    assert errors(at) == []
    order = _order(at.main)
    assert _at(order, "Urgent spots to offer (") < _at(order, ">Volunteer coverage<") < _at(order, TODO_HEAD)
    assert not [part for part in order if "rb-overlay" in part or "tl-home" in part]
    assert not [b for b in at.button if str(b.key or "").startswith(("rb_kpi_", manager_home.WEEK_KEY))]


def test_on_a_phone_the_week_then_the_chips_then_fix_first_then_the_day_then_to_approve(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    monkeypatch.setattr(ui, "use_lists", lambda: True)  # a phone's browser asks for lists (access.py)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    assert at.session_state["home_view"] == "List"  # a phone opens on the List
    order = _order(at.main)
    # Wave 16: the week's day buttons right under the switcher, then the chips, Fix first (the problems first, as
    # Wave 13 had it) and the day; the rest of the rail under it.
    parts = [_at(order, f"button|{manager_home.WEEK_KEY}0"), _at(order, "rb-chips-head"),
             _at(order, "Fix first ("), _at(order, "rb_hold_home_day"), _at(order, "To approve ("),
             _at(order, "On duty</div>"), _at(order, TODO_FOLD)]
    assert parts == sorted(parts), parts
    days = _strip(at)
    assert len(days) == 7 and all(" · " not in d for d in days)  # compact: "Wed 16 ✕", its words spoken


# ---------------------------------------------------------------------------
# (e) The Program switcher keeps its pick
# ---------------------------------------------------------------------------
def test_the_pick_survives_a_change_in_its_counts(monkeypatch, sample_snapshot):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Equestrian", "Recreation"])
    assert errors(at) == [] and switcher(at).value == "Equestrian"
    switcher(at).set_value("Recreation").run()
    assert errors(at) == [] and switcher(at).value == "Recreation"

    def label() -> str:
        options = switcher(at).options
        return next(o for o in options if o.startswith("Recreation")).replace(ui.NBSP, " ")

    before = label()
    # A Recreation lesson today with an instructor on it: everyone on it says they can't make it, through the store.
    evs, staff = sample_snapshot.events, sample_snapshot.staff
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    day = evs[(evs["start"].dt.date == TODAY) & (evs["department"] == "Recreation")]
    lesson = next(e for e in day.to_dict("records") if overview.is_lesson(e) and e["status"] != "cancelled"
                  and [s for s in e["staff"] if s not in vols]
                  and readiness.status_of(e, vols).key == readiness.READY)
    db = at.session_state["_rb_store_sample"]
    for sid in [s for s in lesson["staff"] if s not in vols]:
        db.confirm_shift(PM, "", sid, lesson["event_id"], "declined")
    at.run()
    assert errors(at) == []
    assert label() != before and re.search(r"✕ \d+ needs? an instructor", label()), (before, label())
    assert switcher(at).value == "Recreation"
    assert "Recreation today" in html.unescape(h1s(at)[0])


def test_a_first_visit_pick_on_home_opens_program_schedules_on_it(monkeypatch):
    """Leadership has no program of its own (Program schedules would open on Ski & Snowboard): picking Equestrian on
    Home in a fresh session opens Program schedules on Equestrian."""
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    switcher(at).set_value(EQ).run()
    assert errors(at) == []
    again(monkeypatch, at, "programs")
    assert errors(at) == []
    assert html.unescape(h1s(at)[0]).startswith(f"Program schedules · {C.CALENDARS['equestrian']['label']}")


# ---------------------------------------------------------------------------
# (f) The week strip
# ---------------------------------------------------------------------------
def _marks(text: str) -> dict[str, int]:
    """A strip day's counts by its marks: "Wed 16 · ✕ 1 · ⚠︎ 8" -> {"no_instructor": 1, "conflicts": 8}."""
    out = {}
    for key, mark in (("no_instructor", "✕"), ("need_people", "!"), ("conflicts", "\u26a0\ufe0e")):
        found = re.search(rf"{re.escape(mark)} (\d+)", text)
        out[key] = int(found.group(1)) if found else 0
    return out


def _spoken(at) -> dict[str, str]:
    """Every button's spoken name (ui.name_button)."""
    found = {}
    for m in re.findall(r'data-names="([^"]*)"', "".join(_md(at))):
        found.update(json.loads(html.unescape(m)))
    return found


def _chip(at, kind: str) -> int:
    """The chips' number for `kind`: its pill, or its quiet zero."""
    from roundup.views import chips
    for p in at.button_group:
        if p.key == "home_chips_pick":
            for o in p.options:
                if o.startswith(chips.MARKS[kind]):
                    return int(re.search(r"\d+", o).group(0))
    return 0


def test_the_week_strip_has_seven_days_and_todays_counts_are_the_scoreboards(monkeypatch):
    from roundup.views import chips
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    board = _board(at)  # Whole center's scoreboard: each program's counts for the day
    assert board and not _strip(at)  # Whole center has no week strip
    # One program: its week, Monday to Sunday; today's button says its worst count as the scoreboard does, and its
    # spoken words every count, the conflicts as the chips count them (cp2 #6: bookings with a conflict).
    for program in [p for p in board if p in C.DEPARTMENT_CALENDARS][:3]:
        switcher(at).set_value(program).run()
        assert errors(at) == []
        days = _strip(at)
        assert [d.split(" · ")[0] for d in days] == ["Mon 14", "Tue 15", "Wed 16", "Thu 17", "Fri 18", "Sat 19",
                                                     "Sun 20"]
        row = board[program]
        worst = next(((k, row[k]) for k in ("no_instructor", "need_people") if row.get(k)), None)
        if worst:
            assert days[2] == f"Wed 16 · {chips.label(*worst)}".replace(ui.NBSP, " "), (program, days[2])
        said = _spoken(at)[f"{manager_home.WEEK_KEY}2"]
        found = re.search(r"(\d+) with a conflict", said)
        assert (int(found.group(1)) if found else 0) == _chip(at, "conflicts"), (program, said)
    # Today is navy and bold (the heading color), never orange; the day shown outlined in navy.
    css = next(m for m in _md(at) if "rb-week-key" in m)
    assert f".st-key-{manager_home.WEEK_KEY}2 button p {{ color:var(--rb-heading)" in css
    assert f".st-key-{manager_home.WEEK_KEY}2 button {{ outline:2px solid var(--rb-heading)" in css
    assert "C75B12" not in css.upper()


def test_a_click_on_the_week_strip_opens_that_day_and_the_week_is_worked_out_once(monkeypatch):
    calls = []
    real = overview.week
    monkeypatch.setattr(overview, "week", lambda *a, **kw: calls.append(1) or real(*a, **kw))
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == [] and len(calls) == 1
    at.button(key=f"{manager_home.WEEK_KEY}4").click().run()  # Friday
    assert errors(at) == []
    assert at.query_params["day"] in ("2026-12-18", ["2026-12-18"])
    assert "Friday, December 18" in html.unescape(h1s(at)[0]).replace(ui.NBSP, " ")  # a month holds its day
    assert len(calls) == 1  # the same week: kept
    css = next(m for m in _md(at) if "rb-week-key" in m)
    assert f".st-key-{manager_home.WEEK_KEY}4 button {{ outline" in css  # the day shown
    # Its spoken name says what each mark means.
    names = json.loads(html.unescape(re.search(r'data-names="([^"]*)"', "".join(_md(at))).group(1)))
    assert names[f"{manager_home.WEEK_KEY}4"].startswith("Friday 18") and "(the day shown)" in names[
        f"{manager_home.WEEK_KEY}4"]
    # Another week is worked out again.
    at.button(key="home_next").click().run()
    at.button(key="home_next").click().run()
    at.button(key="home_next").click().run()
    assert errors(at) == [] and len(calls) == 2


# ---------------------------------------------------------------------------
# (g) and note 5: the Team day
# ---------------------------------------------------------------------------
def test_a_recreation_lesson_with_no_instructor_is_in_the_team_days_first_row(monkeypatch, sample_snapshot):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == [] and at.session_state["home_view"] == manager_home.TEAM
    [grid] = [m for m in _md(at) if "rb-td-need" in m]
    found = [i for _, ids in need_bars(grid) for i in ids]
    by_id = sample_snapshot.events.set_index("event_id")
    assert found and {by_id.loc[i, "department"] for i in found} == {"Recreation"}
    # As many as the strip's \u2715 for today.
    assert _marks(_strip(at)[2])["no_instructor"] == len(found)


def test_the_people_on_a_booking_with_a_problem_come_first():
    sam = ev("Sample Recreation lesson B", start="2026-12-16 13:00", end="2026-12-16 15:00", department="Recreation",
             cal="rec", staff=["sam"], event_id="recB", notes="Interns/Volunteer: 2 needed")
    ctx = _ctx(PM, ["Recreation"], extra=(sam,))
    ctx.snap.staff = pd.concat([ctx.snap.staff, staff_df(person("sam", name="Sam Invented"))], ignore_index=True)
    day_live = manager_home.scoped(ctx, "Recreation")
    day_live = day_live[day_live["start"].dt.date == TODAY]
    plain = manager_home.team_people(ctx, TODAY, "Recreation")
    assert set(plain) == {"pat", "sam"}
    assert ctx.status(day_live.set_index("event_id").loc["recB"].to_dict() | {"event_id": "recB"}).key == readiness.NEEDS
    assert manager_home.with_problems(ctx, day_live) == {"sam"}
    ordered = manager_home.team_people(ctx, TODAY, "Recreation", day_live)
    assert ordered[0] == "sam" and sorted(ordered) == sorted(plain)
    # Nothing wrong: the team panel's own order.
    calm = day_live[day_live["event_id"] != "recB"]
    assert manager_home.team_people(ctx, TODAY, "Recreation", calm) == plain


def test_homes_board_links_never_name_a_tab_the_viewer_cant_open(monkeypatch):
    """L14 (Wave 17): Home's links under a program's board go only to tabs Program schedules draws for this viewer:
    the ski Calendar only once the team's calendar is connected, the Audit only for a program manager or
    Leadership."""
    from roundup.views import programs
    lead = SimpleNamespace(view=SimpleNamespace(role="Leadership", staff_id=""))
    staff = SimpleNamespace(view=SimpleNamespace(role="Staff member", staff_id="x"))
    monkeypatch.setattr(programs, "ski_calendar_connected", lambda: False)
    assert not manager_home.may_open_tab(lead, "calendar")
    monkeypatch.setattr(programs, "ski_calendar_connected", lambda: True)
    assert manager_home.may_open_tab(lead, "calendar") and not manager_home.may_open_tab(staff, "calendar")
    assert manager_home.may_open_tab(lead, "audit") and not manager_home.may_open_tab(staff, "audit")
    for program, links in manager_home.BOARD_LINKS.items():
        for words, cal, tab, managers in links:
            label = {"day": "Day", "week": "Week", "audit": "Audit", "horses": "Horses"}.get(tab, tab.title())
            assert managers or label not in programs._MANAGER_TABS, (program, words)


# ---------------------------------------------------------------------------
# cp3a #8, #11, #40, #44: an empty day says so, no Calendars button that picks nothing, a switcher that fits
# ---------------------------------------------------------------------------
def test_an_empty_day_says_so_and_offers_the_next_day_with_lessons(monkeypatch):
    sunday = TODAY + pd.Timedelta(days=4).to_pytimedelta()  # Sun Dec 20: Recreation teaches nothing on a Sunday
    at = open_as(monkeypatch, "home", PM, {"day": sunday.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    said = " ".join(str(m.value) for m in at.markdown).replace(ui.NBSP, " ")
    assert f"No Recreation lessons on Sun Dec {sunday.day}" in said
    assert "Nothing on the calendars that are switched on" not in said
    go = at.button(key="home_next_lessons")
    assert go.label.startswith("Go to Mon Dec 21") or go.label.startswith("Go to ")
    # One calendar or none is no choice, and the Team day lists the staff: no Calendars button either way.
    assert not [x for x in _popover_labels(at.main) if x.startswith("Calendars")]
    go.click().run()
    assert errors(at) == [] and ui.DAY_KEY in at.session_state and at.session_state[ui.DAY_KEY] > sunday


def test_the_ski_board_has_no_calendars_button_and_the_switcher_never_wraps(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[SKI])
    assert errors(at) == [] and at.session_state["home_view"] == manager_home.SKI_BOARD
    assert not [x for x in _popover_labels(at.main) if x.startswith("Calendars")], _popover_labels(at.main)
    assert manager_home.as_select_box(["A", "B"], False, ["Recreation · ✕ 1", "Whole center"]) is False
    long = [f"Program {i} · ✕ 2 need an instructor" for i in range(4)] + ["Whole center · ⚠︎ 6 conflicts"]
    assert manager_home.segments_rem(long) > manager_home.SEGMENTS_REM
    assert manager_home.as_select_box(list("ABCDE"), False, long) is True
