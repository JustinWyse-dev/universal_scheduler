"""Home for program managers and Leadership, day first (views/manager_home.py; owner answers 4a and 4b, Dec 22, 2026;
Wave 23): the ski and Equestrian managers on their own boards, This week beside (or under) the day, the Team day's
people with problems first, Showing keeping its pick, and the order of the parts on a computer and a phone.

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
from roundup.views import home, manager_home

from .conftest import ev, person, staff_df
from .test_home import LEAD, PM, TODAY, VT, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_manager_home import _choices, _ctx, need_bars, switcher
from .test_pages import again, errors, h1s, open_as

WHOLE = manager_home.WHOLE
SKI, EQ = manager_home.SKI, manager_home.EQ


def _md(at) -> list[str]:
    return [str(m.value) for m in at.markdown]


def _first(at, needle: str) -> int:
    """The place of the first markdown on the page holding `needle` (the page's elements in the order drawn)."""
    return next(i for i, text in enumerate(_md(at)) if needle in text)


TODO_HEAD = "<h2 class='rb-h2'>To do</h2>"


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
    """This week's days, as they read (no-break spaces as spaces)."""
    return [b.label.replace(ui.NBSP, " ") for b in at.button if str(b.key or "").startswith(manager_home.WEEK_KEY)]


# ---------------------------------------------------------------------------
# (b) The ski and Equestrian managers land on their own boards
# ---------------------------------------------------------------------------
def test_a_ski_program_manager_lands_on_the_ski_board(monkeypatch):
    """The ski manager's Home (design 3.5): Needs you today in two lines across the full width, the board at the full
    width, This week under it. No right column, no links under the board, no chip line."""
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[SKI])
    assert errors(at) == []
    text = "\n".join(_md(at))
    assert "rb-halves" in text  # the ski sheet's board
    title = html.unescape(h1s(at)[0])
    assert title.startswith("Home") and "Ski & Snowboard today" in title
    order = _order(at.main)
    assert (_at(order, "|rb_ff_line_home|") < _at(order, "rb-halves") < _at(order, f"|{manager_home.WEEK_BOX}|"))
    assert not [k for k in order if f"|{home_rail_box()}|" in k]  # no right column
    assert not _page_links(at.main) or all("tab=" not in q for _, q in _page_links(at.main))
    assert not [p for p in at.button_group if p.key == "home_chips_pick"]
    assert not [b for b in at.button if str(b.key or "").startswith("home_chips_")]


def home_rail_box() -> str:
    from roundup.views import home_rail
    return home_rail.RAIL_BOX


def test_an_equestrian_manager_and_leadership_picking_equestrian_land_on_the_day_sheet(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[EQ])
    assert errors(at) == []
    assert any("rb-daysheet" in m for m in _md(at))
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == [] and not any("rb-daysheet" in m for m in _md(at))
    switcher(at).set_value(EQ).run()
    assert errors(at) == [] and any("rb-daysheet" in m for m in _md(at))
    # Another program opens on its Team day.
    other = next(p for p in _choices(at) if p not in (EQ, SKI, WHOLE))
    switcher(at).set_value(other).run()
    assert errors(at) == [] and not any("rb-daysheet" in m for m in _md(at))
    assert any("rb-dp-grid" in m or "rb-pline" in m for m in _md(at))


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
    # Home's board is the board alone (research F3/L0): no Short strip of its own (Needs you today holds the day's
    # fixes), while Program schedules' ski Day tab keeps it.
    monkeypatch.setattr(ui, "_board_component", None)
    assert not [b for b in at.button if str(b.key or "").startswith("rb_strip_r_ski_home_")]
    # The Equestrian Day sheet's lessons too.
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[EQ])
    [sheet] = [m for m in _md(at) if "rb-daysheet" in m]
    asked = json.loads(html.unescape(re.search(r'data-rb-open="([^"]*)"', sheet).group(1)))
    monkeypatch.setattr(ui, "_board_component", lambda **kw: SimpleNamespace(open=json.dumps(asked)))
    at.run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["ids"] == asked["ids"]


# ---------------------------------------------------------------------------
# (c) Day first
# ---------------------------------------------------------------------------
def test_the_day_then_needs_you_today_and_this_week_and_nothing_under_them(monkeypatch):
    for role, depts, picture in ((PM, ["Recreation"], "rb-dp-grid"), (PM, [EQ], "rb-daysheet"), (LEAD, None, None)):
        at = open_as(monkeypatch, "home", role, {"day": TODAY.isoformat()}, **({"view_depts": depts} if depts else {}))
        assert errors(at) == [], (role, depts)
        order = _order(at.main)
        # The title row, then the day on the left and on the right Needs you today over This week; Equestrian's Day
        # sheet, like the ski board, at the full width under Needs you today's two lines (research F5).
        day_at, needs_at = _at(order, picture or f"|{home.DAY_BOX}|"), _at(order, "|home_ff_home|")
        first, second = (needs_at, day_at) if depts == [EQ] else (day_at, needs_at)
        parts = [_at(order, "|home_toolbar|"), first, second, _at(order, f"|{manager_home.WEEK_BOX}|")]
        assert parts == sorted(parts), (role, depts, parts)
        if depts == [EQ]:
            assert not [k for k in order if f"|{home_rail_box()}|" in k]  # no right column
        assert len(_strip(at)) == 7  # every planner Home has This week, Whole center too
        for gone in ("rb-chips-head", "rb_kpi_0", "|All of To do (", "Who's working", "On duty</div>", "rb-plines",
                     "Shifts you offered", ">Next 14 days<"):
            assert not [p for p in order if gone in p], (role, gone)
    # The volunteer team (home._team_frame): Urgent spots to offer, its coverage board, and nothing else but a fold
    # of what changed. No tiles, no timeline or time blocks, no To do, On duty or Availability.
    at = open_as(monkeypatch, "home", VT, {"day": TODAY.isoformat()})
    assert errors(at) == []
    order = _order(at.main)
    assert _at(order, "Urgent spots to offer (") < _at(order, ">Volunteer coverage<")
    assert not [part for part in order if "rb-overlay" in part or "tl-home" in part or TODO_HEAD in part
                or "On duty</div>" in part or ">Availability<" in part]
    assert not [b for b in at.button if str(b.key or "").startswith(("rb_kpi_", manager_home.WEEK_KEY))]


def test_on_a_phone_needs_you_today_then_the_day_then_this_week(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    monkeypatch.setattr(ui, "use_lists", lambda: True)  # a phone's browser asks for lists (access.py)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    order = _order(at.main)
    parts = [_at(order, "|home_toolbar|"), _at(order, "|home_ff_home|"), _at(order, "rb_hold_home_day"),
             _at(order, f"button|{manager_home.WEEK_KEY}0")]
    assert parts == sorted(parts), parts
    assert len(_strip(at)) == 7


# ---------------------------------------------------------------------------
# (e) The Program switcher keeps its pick
# ---------------------------------------------------------------------------
def test_the_pick_survives_a_change_in_its_counts(monkeypatch, sample_snapshot):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Equestrian", "Recreation"])
    assert errors(at) == [] and switcher(at).value == "Equestrian"
    switcher(at).set_value("Recreation").run()
    assert errors(at) == [] and switcher(at).value == "Recreation"

    def needs() -> int:
        found = [re.search(r"Needs you today \((\d+)\)", m) for m in _md(at)]
        return next((int(f.group(1)) for f in found if f), 0)

    before = needs()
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
    assert needs() > before
    assert switcher(at).value == "Recreation" and _choices(at) == ["Equestrian", "Recreation", WHOLE]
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


def test_this_week_has_seven_days_and_says_the_worst_count(monkeypatch):
    from roundup.views import chips
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert len(_strip(at)) == 7  # Whole center too: the center's worst count per day
    for program in [p for p in _choices(at) if p in C.DEPARTMENT_CALENDARS][:3]:
        switcher(at).set_value(program).run()
        assert errors(at) == []
        days = _strip(at)
        assert [d.split(" · ")[0] for d in days] == ["Mon 14", "Tue 15", "Wed 16", "Thu 17", "Fri 18", "Sat 19",
                                                     "Sun 20"]
        for d in days:  # each its worst count in a mark, a number and words, or what the day holds
            tail = d.split(" · ", 1)[1]
            # a day whose picture still marks a problem the counts leave out says so (never "✓ All ready")
            assert (re.fullmatch(r"[✕!\u26a0]\ufe0e? \d+ [a-z].*", tail) or tail in ("No lessons", "✓ All ready")
                    or tail in (manager_home.ENDED_LEFT, manager_home.OTHERS_LEFT, "! needs people")
                    or re.fullmatch(r"\d+ lessons?", tail)), d
        said = _spoken(at)[f"{manager_home.WEEK_KEY}2"]
        assert said.startswith("Wednesday 16 (today)")
    # The day shown is navy and bold (the heading color) with a navy bar at its start, never orange; today underlined.
    css = next(m for m in _md(at) if "rb-week-key" in m)
    assert f".st-key-{manager_home.WEEK_KEY}2 button p {{ color:var(--rb-heading)" in css
    assert f".st-key-{manager_home.WEEK_KEY}2 button {{ box-shadow:inset 3px 0 0 var(--rb-heading)" in css
    assert "C75B12" not in css.upper()
    assert chips.MARKS["no_instructor"] == "✕"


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
    assert f".st-key-{manager_home.WEEK_KEY}4 button {{ box-shadow" in css  # the day shown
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
    assert errors(at) == []
    [grid] = [m for m in _md(at) if "rb-td-need" in m]
    bars = need_bars(grid)
    assert bars and all(label.startswith("\u2715 No instructor: ") for label, _ in bars)
    # Home's Open row is still: no bar opens anything on its own (Needs you today has the fix).
    assert all(ids == [] for _, ids in bars) and "rb-td-pin" in grid
    # As many as This week's \u2715 for today.
    assert _marks(_strip(at)[2])["no_instructor"] == len(bars)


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


def test_the_ski_board_has_no_calendars_button(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[SKI])
    assert errors(at) == [] and any("rb-halves" in m for m in _md(at))
    assert not [x for x in _popover_labels(at.main) if x.startswith("Calendars")], _popover_labels(at.main)
