"""Wave 13, names and marks on Home's pictures: a booking says its program in words ("Archery · Morning Group", never
"AR - Morning Group"), the code only as the last thing that fits; every Timeline bar carries the same status marks
and looks as the Calendar; a counted bar says what it holds and its worst problem; a head count says what it counts;
the List has a Now row on today; a phone's header is one line.

Invented names and data only."""
from __future__ import annotations

import html
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import calendars, data, people, readiness, rules, theme, ui
from roundup.access import Settings

from .conftest import ev, events, person, staff_df

DAY = date(2026, 12, 9)
STAFF = staff_df(person("sawyer-tamarack", name="Sawyer Tamarack"), person("indy-talus", name="Indy Talus"),
                 person("remy-aspen", "volunteer", name="Remy Aspen"))


def _ctx(*rows: dict, day: date = DAY) -> ui.Context:
    snap = data.Snapshot("sample", Path("."), calendars.assign(events(*rows), STAFF), STAFF, pd.DataFrame())
    return ui.Context(snap, pd.DataFrame(columns=rules.VIOLATION_COLUMNS), pd.DataFrame(),
                      ui.View(role="Program manager"), day)


def _rec(ctx: ui.Context, event_id: str) -> dict:
    row = ctx.snap.events[ctx.snap.events["event_id"] == event_id].iloc[0].to_dict()
    row["s"], row["e"] = row["start"], row["end"]
    return row


def _group(event_id="grp", title="AR - Morning Group", start="10:30", end="12:00", **kw) -> dict:
    kw = {"staff": ["indy-talus"], **kw}
    return ev(title, f"2026-12-09 {start}", f"2026-12-09 {end}", event_id=event_id, **kw)


def _lesson(event_id, start="09:00", end="10:00", **kw) -> dict:
    kw = {"title": "Ski lesson · W.D.", "event_type": "individual lesson", "department": "Ski & Snowboard",
          "code": "SKI", "staff": ["sawyer-tamarack"], **kw}
    return ev(kw.pop("title"), f"2026-12-09 {start}", f"2026-12-09 {end}", event_id=event_id, **kw)


# ---------------------------------------------------------------------------
# a. Names, not codes (pure)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("title,code,named", [
    ("AR - Morning Group", "AR", "Archery · Morning Group"),
    ("PB - Q.M.", "PB", "Pickleball · Q.M."),
    ("AR", "AR", "Archery"),
    ("CY - Cycling", "CY", "Cycling"),                  # a title that only names its program says it once
    ("AR: Morning Group", "AR", "Archery · Morning Group"),
    ("SSH - Juniper Elementary (sample)", "SS", "Snowshoeing · Juniper Elementary (sample)"),
    ("NS/SSH - Ridge Middle (sample)", "NS/SS", "Nordic Skiing and Snowshoeing · Ridge Middle (sample)"),
])
def test_a_title_that_starts_with_its_own_code_says_its_program_in_words(title, code, named):
    assert readiness.named_title({"title": title, "program_code": code}) == named
    assert readiness.named_title(pd.Series({"title": title, "program_code": code})) == named  # a row too


@pytest.mark.parametrize("title,code", [
    ("TB - Morning Group", "AR"),              # another program's code first
    ("SOAR · J.S.", "SKI"),                    # a ski sheet session whose name isn't its code
    ("Staff meeting", ""),                     # no code
    ("ZZ - Morning Group", "ZZ"),              # a code Roundup doesn't know
    ("Indoor Climbing - Winter Session 1", "IC"),  # already names its program
    ("Ski lesson · W.D.", "SKI"),
])
def test_every_other_title_stays_exactly_as_it_is(title, code):
    assert readiness.named_title({"title": title, "program_code": code}) == title


def test_program_name_reads_the_first_part_and_the_aliases():
    assert readiness.program_name("AR") == "Archery"
    assert readiness.program_name("IC/TB") == "Indoor Climbing"
    assert readiness.program_name("SSH") == "Snowshoeing" and readiness.program_name("EQ") == "Equine Assisted Learning"
    assert readiness.program_name("ZZ") == "" and readiness.program_name(None) == ""


def test_named_cards_only_where_asked():
    """card_text(named=True) is Home's; the Calendar, the boards and Details keep the booking's own title."""
    ctx = _ctx(_group())
    rec = ctx.by_id["grp"]
    assert ui.card_text(rec, ctx, named=True).startswith("Archery · Morning Group · ")
    assert ui.card_text(rec, ctx).startswith("AR - Morning Group · ")


def test_a_row_never_says_ready_beside_a_conflict(monkeypatch):
    """Home's List and a volunteer's shifts (ui.card_text): a Ready booking with a conflict reads "⚠︎ Conflict" in
    Ready's place, one status, as the week boards and the chips count it (cp3a #14). Another status keeps its words
    and the conflict beside them."""
    ctx = _ctx(_group(), _group("open", "AR - Open Group", staff=[]))
    monkeypatch.setitem(ctx.__dict__, "conflict_ids", {"grp", "open"})
    ready = ui.card_text(ctx.by_id["grp"], ctx, named=True)
    assert ctx.status(ctx.by_id["grp"]).key == readiness.READY
    assert "✓ Ready" not in ready and ready.startswith("Archery · Morning Group · ⚠︎ Conflict · "), ready
    short = ui.card_text(ctx.by_id["open"], ctx, named=True)
    assert "? Staffing unknown · ⚠︎ Conflict" in short, short


# ---------------------------------------------------------------------------
# b. A head count says what it counts
# ---------------------------------------------------------------------------
def test_a_head_count_says_what_it_counts():
    base = {"title": "AR - Sample Charter Academy", "event_type": "day group", "group_name": "",
            "capacity": float("nan"), "waitlisted": float("nan"), "status": "confirmed"}
    assert people.participants({**base, "booked": 8.0}) == ["8 booked"]
    assert people.participants({**base, "booked": 8.0, "status": "estimate"}) == ["about 8 people"]
    assert people.participants({**base, "booked": 8.0, "capacity": 12.0}) == ["8 of 12"]
    # A title that says the count names it already: it isn't said again after the title.
    assert people.named_in("2 booked", "Group lesson · 2 riders")
    assert not people.named_in("2 booked", "Group lesson · 12 riders")


# ---------------------------------------------------------------------------
# c. Timeline labels: names first, never a code (owner, Dec 23, 2026: names everywhere; last, the marks alone)
# ---------------------------------------------------------------------------
def test_an_archery_bars_labels_step_down_to_its_name_and_never_to_its_marks_alone():
    ctx = _ctx(_group())
    bar = ui._single("rec", _rec(ctx, "grp"), ctx)
    inside, after = ui.label_steps(bar)
    assert all(t.startswith("✓ Archery · ") for t in inside[:-3])
    # Its name last, never "AR" and never a mark alone (Wave 23): narrower, the bar shows its color and outline.
    assert inside[-3:] == ["✓ Archery 10:30", "✓ Archery", "Archery"]
    assert after == ["✓ Archery · Morning Group", "✓ Archery 10:30", "✓ Archery", "Archery"]  # never the bare code
    assert bar["code"] == "AR" and bar["name"] == "✓ Archery"
    assert bar["tip_title"] == "AR - Morning Group"  # the booking's own title stays with it (opening Details)
    assert bar["tip_what"] == "Archery · Morning Group"  # the hover text names the program in words


# ---------------------------------------------------------------------------
# d. The same marks and looks as the Calendar
# ---------------------------------------------------------------------------
def test_a_bar_with_no_instructor_is_red_and_its_labels_lead_with_the_mark():
    ctx = _ctx(_group(staff=[], notes="NOT STAFFED"))
    bar = ui._single("rec", _rec(ctx, "grp"), ctx)
    assert (bar["mark"], bar["look"]) == ("✕", readiness.NO_INSTRUCTOR)
    assert all(t.startswith("✕ ") for t in bar["fits"]) and bar["short"].startswith("✕ ")
    assert bar["tip_status"].startswith("✕ No instructor")
    red = theme.status_colors(readiness.NO_INSTRUCTOR)
    assert ui.bar_look(bar, {"fill": "#eee", "bar": "#333"}, "#111") == {
        "fill": red["fill"], "stroke": red["border"], "sw": 1.0, "ink": red["text"]}


def test_needs_people_gets_an_orange_border_and_ready_stays_as_the_calendar_draws_it():
    ctx = _ctx(_group(event_id="vol", notes="Interns/Volunteer: 2 volunteers needed"), _group(event_id="ok"))
    vol, ok = (ui._single("rec", _rec(ctx, i), ctx) for i in ("vol", "ok"))
    assert (vol["mark"], vol["look"]) == ("!", readiness.NEEDS) and vol["label"].startswith("! Needs")
    orange = theme.status_colors(readiness.NEEDS)
    assert ui.bar_look(vol, {"fill": "#eee", "bar": "#333"}, "#111") == {
        "fill": "#eee", "stroke": orange["border"], "sw": ui.NEEDS_BORDER_PX, "ink": "#111"}
    assert (ok["mark"], ok["look"]) == ("✓", readiness.READY)
    assert ui.bar_look(ok, {"fill": "#eee", "bar": "#333"}, "#111") == {"fill": "#eee", "stroke": "#333", "sw": 1.0,
                                                                        "ink": "#111"}


def test_a_conflict_leads_with_its_mark_beside_the_status_and_a_change_leads_with_the_pencil(monkeypatch):
    ctx = _ctx(_group(staff=[], notes="NOT STAFFED"), _group(event_id="two", start="13:00", end="14:00"))
    ctx.__dict__["conflict_ids"] = {"grp", "two"}  # the day's conflict ids, as the Calendar's chip counts them
    bar = ui._single("rec", _rec(ctx, "grp"), ctx)
    assert bar["mark"] == "✕ \u26a0\ufe0e" and bar["conflict"]
    assert bar["label"].startswith("✕ No instructor · \u26a0\ufe0e Conflict · ")  # its problems in words first
    assert "\u26a0\ufe0e Conflict" in bar["tip_status"]
    monkeypatch.setattr(ui, "change_lines", lambda c, e: ["Bay C. in place of Ash R. · 7:00 AM"])
    changed = ui._single("rec", _rec(ctx, "two"), ctx)
    # The pencil first, then the problem in words (a ready booking with a conflict says the conflict, never ✓ alone).
    assert changed["label"].startswith("✎ \u26a0\ufe0e Conflict · Archery")
    assert changed["short"].startswith("✎ \u26a0\ufe0e Conflict · Archery")
    assert changed["code"] == "AR"  # the bare code stays bare


def test_the_chart_draws_each_look_and_names_every_mark_once(monkeypatch):
    ctx = _ctx(_group(staff=[], notes="NOT STAFFED"),
               _group(event_id="two", title="AR - Afternoon Group", start="13:00", end="14:00"))
    ctx.__dict__["conflict_ids"] = {"two"}
    drawn, captions = {}, []
    monkeypatch.setattr(ui.st, "session_state", {})
    monkeypatch.setattr(ui, "_allday_strip", lambda *a, **kw: None)
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(data, "mountain_now", lambda: pd.Timestamp("2026-12-01 09:00"))
    monkeypatch.setattr(ui.st, "altair_chart", lambda chart, **kw: drawn.update(chart=chart))
    monkeypatch.setattr(ui.st, "caption", lambda text, **kw: captions.append(text))
    ui.day_timeline(ctx.snap.events, DAY, ctx, "home")
    spec = drawn["chart"].to_dict()
    rows = {r["key"]: r for d in spec["datasets"].values() for r in d if "key" in r and "fillc" in r}
    red = theme.status_colors(readiness.NO_INSTRUCTOR)
    by_what = {r["What"]: r for r in rows.values()}
    # The hover text names the program in words, as the labels do (owner, Dec 23, 2026: names everywhere).
    assert "AR - Morning Group" not in by_what
    morning, afternoon = by_what["Archery · Morning Group"], by_what["Archery · Afternoon Group"]
    assert (morning["fillc"], morning["inkc"]) == (red["fill"], red["text"])
    assert afternoon["conflict"] and not morning["conflict"]
    assert {r["Status"].split(" ·")[0] for r in rows.values()} == {"✕ No instructor", "✓ Ready"}
    # The conflict's dashed outline is its own layer, drawn first (under the bars).
    first = spec["layer"][0]
    assert first["mark"]["strokeDash"] == [5, 3] and first["mark"]["stroke"] == theme.conflict_colors()["border"]
    assert captions == []  # no key under the chart since Wave 23: Help says what each mark means


# ---------------------------------------------------------------------------
# e. A counted bar says what it holds and its worst problem
# ---------------------------------------------------------------------------
def test_a_cluster_says_what_it_holds_and_how_many_need_an_instructor():
    ctx = _ctx(_lesson("a"), _lesson("b"), _lesson("c", staff=[], notes="NOT STAFFED"))
    evs = [_rec(ctx, i) for i in ("a", "b", "c")]
    bar = ui._cluster("ski", evs, ctx)
    assert bar["tip_title"] == "3 lessons · ✕ 1 needs an instructor"
    # Its worst problem in words first, then what it holds; never "▦" (Wave 23).
    assert bar["label"] == "✕ 1 needs an instructor · 3 lessons" and bar["look"] == readiness.NO_INSTRUCTOR
    assert ui._cluster("ski", evs[:2], ctx)["tip_title"] == "2 lessons"  # nothing to fix: what it holds
    assert ui._cluster("ski", evs)["label"] == "3 lessons"  # no context: no marks


# ---------------------------------------------------------------------------
# f. The List has a Now row on today
# ---------------------------------------------------------------------------
def _list(monkeypatch, ctx, day, now):
    drawn: list[str] = []
    monkeypatch.setattr(data, "mountain_now", lambda: pd.Timestamp(now).to_pydatetime())
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: drawn.append(f"md:{body}"))
    monkeypatch.setattr(ui.st, "button", lambda label, **kw: drawn.append(f"btn:{label}"))
    monkeypatch.setattr(ui.st, "info", lambda body, **kw: drawn.append(f"info:{body}"))
    ui.day_list(ctx.snap.events, day, ctx, "home")
    return drawn


def test_the_list_on_today_has_a_now_row_between_what_started_and_what_hasnt(monkeypatch):
    ctx = _ctx(_group(event_id="early", start="09:00", end="10:00"), _group(event_id="late", start="11:00",
                                                                             end="12:00"))
    drawn = _list(monkeypatch, ctx, DAY, "2026-12-09 10:43")
    assert [d[:4] for d in drawn] == ["btn:", "md:<", "btn:"]
    assert "Now, 10:43" in drawn[1] and "rb-list-now" in drawn[1]
    assert "Archery · Morning Group" in drawn[0]  # the List says the program in words
    # After the last booking: the Now row last. Another day: none.
    assert "rb-list-now" in _list(monkeypatch, ctx, DAY, "2026-12-09 15:00")[-1]
    other = _ctx(_group(event_id="early", start="09:00", end="10:00"), day=date(2026, 12, 8))
    assert not any("rb-list-now" in d for d in _list(monkeypatch, other, DAY, "2026-12-08 10:43"))


# ---------------------------------------------------------------------------
# g. A phone's header is one line
# ---------------------------------------------------------------------------
def test_a_phones_header_leaves_out_the_dates_covered(monkeypatch):
    snap = SimpleNamespace(window=("2026-12-07", "2027-01-10"), mode="sample", refreshed_at="2026-12-09T00:00:00")
    ctx = SimpleNamespace(snap=snap, view=SimpleNamespace(viewing_as="Viewing as Program manager", programs=[]))
    sent: list[str] = []
    monkeypatch.setattr(ui.st, "session_state", {})
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append(body))
    monkeypatch.setattr(data, "source_times", lambda s: [])
    monkeypatch.setattr(data, "mountain_today", lambda: date(2026, 12, 9))
    for phone in (True, False):
        sent.clear()
        monkeypatch.setattr(ui, "is_phone", lambda p=phone: p)
        ui.header(ctx)
        text = re.sub(r"<[^>]+>", " ", sent[0])
        assert "covers" not in text, phone  # never words of their own on the line
        if not phone:  # in the top bar's corner (Wave 23): the dates covered are Data as of's title there
            corner = html.unescape(re.search(r'data-corner="([^"]*)"', sent[0]).group(1)).replace("\u00a0", " ")
            assert "title='covers Dec 7" in corner, corner
        assert "Sample data" in text and "Viewing as Program manager" in text
        stamp = re.search(r"Data as of ([^<]*?)\s{2}", text + "  ").group(1).replace("\u00a0", " ")
        assert stamp.startswith("12:00") if phone else stamp.startswith("Wed Dec 9"), (phone, stamp)
