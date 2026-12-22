"""Conflicts count what is yours to decide (rulesettings.yours: the role that answers for a rule, a program
manager on its own programs, Leadership on a program manager's rules too). The menu's badge, the bottom line,
Fix first and To do count by it, and the rest waits on the team that decides it. A rule NAC hasn't confirmed
names no source on its cards, and a staff member's own check about their hours is said to them. Invented sample
data only; data/raw/ points at an empty folder, and today is pinned to the sample's own week."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest

from roundup import catalog, data, rules, rulesettings, todo, ui
from roundup import config as C
from roundup.views import conflicts
from tests.conftest import ev, events, person, staff_df
from tests.test_pages import errors, run_page

PM, LEAD, STAFF = "Program manager", "Leadership", "Staff member"
LODGE, GROUPS = "Lodge & operations", "Group reservations"
REC = ["Recreation"]


@pytest.fixture(autouse=True)
def sample_week(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    # Today in the sample's own week (8:00 AM), so its hits are still ahead whatever the real date is.
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8)))
    monkeypatch.setattr(data, "mountain_today", lambda: C.SAMPLE_ANCHOR_DATE)


def _text(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", markup)).replace(ui.NBSP, " ").replace("\u2060", "")


def _line(at) -> str:
    [line] = [m.value for m in at.markdown if "rb-bluf-line" in m.value]
    return _text(line)


def _badge(at) -> str:
    [badge] = [p.proto.label for p in at.get("page_link") if p.proto.label.startswith("Conflicts")]
    return badge


def _context(at, role: str, programs=()) -> ui.Context:
    """The page's own data, as ui.context() gives it to `role` (the store the run used)."""
    db = at.session_state["_rb_store_sample"]
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role, departments=list(programs)),
                      C.SAMPLE_ANCHOR_DATE, db, plans)


def _due(ctx: ui.Context) -> list[dict]:
    """The open conflicts the page's default dates hold (today and the next 27 days), worked out here."""
    first = C.SAMPLE_ANCHOR_DATE
    last = min(ui.covered_dates(ctx)[1], first + timedelta(days=ui.CONFLICT_DAYS - 1))
    out = []
    for r in ctx.scoped_violations.to_dict("records"):
        reach = r["date"] + timedelta(days=6) if r["rule_id"] in rules.WEEKLY_RULES else r["date"]
        if (r["severity"] == "conflict" and str(r.get("review_state") or "") not in ("in_hand", "waiting")
                and reach >= first and r["date"] <= last):
            out.append(r)
    return out


def _mine(ctx: ui.Context, hits: list[dict]) -> list[dict]:
    return [r for r in hits if rulesettings.answers_for(
        ctx.view.role, r["rule_id"], rulesettings.hit_departments(r, ctx.by_id, ctx.snap.staff), ctx.view.programs)]


def _listed(at, ctx: ui.Context) -> tuple[list[dict], list[dict]]:
    """(the hits Fix first lists, the hits Waiting on others lists), found by the cards they link to."""
    by_anchor = {f"rb-c-{ui.wkey(r['key'])}": r for r in ctx.scoped_violations.to_dict("records")}
    waiting = [e for e in at.expander if e.label.startswith("Waiting on others")]
    folded = "".join(m.value for e in waiting for m in e.markdown)
    lists = [m.value for m in at.markdown if "rb-bluf-list" in m.value and m.value not in folded]

    def hits(markup: str) -> list[dict]:
        return [by_anchor[a] for a in re.findall(r"href='#(rb-c-[0-9a-f]+)'", markup)]
    return hits("".join(lists)), hits(folded)


# ---------------------------------------------------------------------------
# A program manager for Recreation only
# ---------------------------------------------------------------------------
def test_the_badge_and_the_bottom_line_count_what_is_yours_to_decide(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    assert errors(at) == []
    ctx = _context(at, PM, REC)
    due = _due(ctx)
    mine = _mine(ctx, due)
    # The sample plants hits Leadership and Lodge & operations decide in Recreation's bookings too.
    assert 0 < len(mine) < len(due)
    line = _line(at)
    found = re.search(r"^\S+ (\d+) conflicts? (?:is|are) yours to decide from Dec 7 to \w{3} \d+; (\d+) more "
                      r"(?:is|are) waiting on (.+?)\. ", line)
    assert found, line
    assert int(found.group(1)) == len(mine) == ui.decisions_due(ctx)
    assert _badge(at) == f"Conflicts ({len(mine)})"
    # Whom the rest wait on, by the catalog's approvers, the most first, and adding up.
    others = int(found.group(2))
    named = re.findall(r"(Leadership|Lodge & operations|another program manager|other program managers|"
                       r"the volunteer team) \((\d+)\)", found.group(3))
    assert named and sum(int(n) for _, n in named) == others
    assert [int(n) for _, n in named] == sorted((int(n) for _, n in named), reverse=True)
    assert "Start with" in line
    [folded] = [e for e in at.expander if e.label.startswith("Waiting on others")]
    assert folded.label == f"Waiting on others{ui.NBSP}({others})"


def test_fix_first_lists_only_yours_and_the_rest_wait_on_others(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    assert errors(at) == []
    ctx = _context(at, PM, REC)
    first, waiting = _listed(at, ctx)
    assert first and waiting
    for r in first:
        assert rulesettings.answers_for(PM, r["rule_id"], rulesettings.hit_departments(r, ctx.by_id, ctx.snap.staff),
                                        REC), r["key"]
    for r in waiting:
        assert not rulesettings.answers_for(PM, r["rule_id"],
                                            rulesettings.hit_departments(r, ctx.by_id, ctx.snap.staff), REC), r["key"]
    md = [m.value for m in at.markdown]
    assert md.index("<h2 class='rb-h2'>Fix first</h2>") < md.index(next(m for m in md if "rb-bluf-list" in m))


def test_no_card_names_a_source_still_to_confirm(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    assert errors(at) == []
    page = [m.value for m in at.markdown]
    assert not any("TO CONFIRM" in m for m in page)  # the catalog's own marker, anywhere on the page
    # Cards of the rules NAC has confirmed still say where the rule comes from; none says "Numbers to confirm".
    cards = [m for m in page if "Rule from:" in m]
    assert cards and all("Numbers to confirm" not in m for m in cards)
    hours = [m for m in page if "rb-cc-meta" in m and "Decided by: Leadership" in m]
    assert hours  # Recreation's own people's hours and days off: cards with no source line under them
    confirmed = {catalog.rule(r).source for r in rules.RULE_NAMES if catalog.rule(r).status == "confirmed"}
    assert {re.sub(r"^Rule from: ", "", _text(m)) for m in cards} <= confirmed
    # The Rules tab says the source isn't confirmed yet, in words, and keeps "Numbers to confirm".
    at.session_state["rs-x-weekly_hours"] = True
    at.run()
    assert errors(at) == []
    [body] = [m.value for m in at.markdown if "Who may change it" in m.value]
    assert "Source not confirmed yet" in body and "Numbers to confirm" in body and "TO CONFIRM" not in body


def test_the_rules_tab_names_a_confirmed_source():
    """A source the catalog names in full stays as it is ("From: Room mailboxes and GoMeddo")."""
    r = catalog.rule("room_double_booked")
    assert r.status == "confirmed" and "TO CONFIRM" not in r.source.upper()
    assert "TO CONFIRM" in catalog.rule("weekly_hours").source  # what the Rules tab words instead


# ---------------------------------------------------------------------------
# Leadership, and a role that runs no rule
# ---------------------------------------------------------------------------
def test_leadership_decides_hours_days_off_and_a_program_managers_rules(monkeypatch):
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == []
    ctx = _context(at, LEAD)
    due = _due(ctx)
    mine = _mine(ctx, due)
    assert {rulesettings.decider(r["rule_id"]) for r in mine} == {LEAD, PM}
    assert {"weekly_hours", "days_off"} <= {r["rule_id"] for r in mine}
    rest = [r for r in due if r not in mine]
    assert rest and {rulesettings.decider(r["rule_id"]) for r in rest} <= {LODGE, "Volunteer team"}
    assert _badge(at) == f"Conflicts ({len(mine)})"
    assert re.search(rf"\b{len(mine)} conflicts are yours to decide from Dec 7 to \w{{3}} \d+; {len(rest)} more are "
                     rf"waiting on Lodge & operations \({len(rest)}\)\.", _line(at)), _line(at)
    first, waiting = _listed(at, ctx)
    assert first[0]["rule_id"] in rules.WEEKLY_RULES  # Monday's hours and days off come first
    assert all(rulesettings.decider(r["rule_id"]) in (LEAD, PM) for r in first)
    assert waiting and all(rulesettings.decider(r["rule_id"]) == LODGE for r in waiting)


def test_nothing_is_yours_when_you_run_no_rule(monkeypatch):
    at = run_page(monkeypatch, "conflicts", GROUPS)
    assert errors(at) == []
    line = _line(at)
    assert re.match(r"^\S+ Nothing is yours to decide from Dec 7 to \w{3} \d+\. \d+ conflicts are waiting on ", line), \
        line
    assert "Start with" not in line and _badge(at) == "Conflicts"
    assert "<h2 class='rb-h2'>Fix first</h2>" not in [m.value for m in at.markdown]
    assert [e.label for e in at.expander if e.label.startswith("Waiting on others")]


# ---------------------------------------------------------------------------
# A staff member's own check
# ---------------------------------------------------------------------------
def test_a_staff_members_own_check_is_said_to_them(monkeypatch):
    from roundup import planning
    at = run_page(monkeypatch, "conflicts", STAFF)
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    plans = planning.Plans.from_store(db)
    snap = data.load_snapshot("sample")
    # An instructor with weekly hours on file, teaching a lesson this week (the first one, by when it starts).
    instructors = set(snap.staff.loc[snap.staff["role"] != "volunteer", "staff_id"])
    ev_ = snap.events
    taught = ev_[ev_["event_type"].isin(C.PROGRAM_EVENT_TYPES) & ~ev_["all_day"]
                 & (ev_["start"].dt.date >= C.SAMPLE_ANCHOR_DATE)
                 & (ev_["start"].dt.date < C.SAMPLE_ANCHOR_DATE + timedelta(days=7))].sort_values("start")
    lesson, sid = next((e, s) for e in taught.to_dict("records") for s in sorted(instructors & set(e["staff"]))
                       if planning.hours_on(plans, s, e["start"].date()))
    name = snap.staff.set_index("staff_id").at[sid, "name"]
    # Their hours that day now end before the lesson starts: it's outside them (a check).
    pats = db.rows("availability_patterns")
    for pid in pats[(pats["staff_id"] == sid) & (pats["weekday"] == lesson["start"].weekday())]["id"]:
        db.update("availability_patterns", int(pid), PM, "Weekly hours", start_time="05:00", end_time="06:00")
    assert planning.available(planning.Plans.from_store(db), sid, lesson["start"], lesson["end"]) is False
    at.session_state["view_person"] = sid
    at.session_state["conf_show"] = ["To review", "Checks"]
    at.run()
    assert errors(at) == []
    page = " ".join(_text(m.value) for m in at.markdown)
    assert f"Check you can do “{lesson['title']}”" in page
    assert "This lesson is outside the hours you gave. Update your weekly hours on My availability or tell your " \
           "program manager." in page
    assert f"outside {name}'s weekly hours" not in page and f"Check with {name}" not in page
    # A planner keeps the rule's own words about the person.
    lead = run_page(monkeypatch, "conflicts", LEAD)
    lead.session_state["conf_show"] = ["To review", "Checks"]
    lead.session_state["conf_rules"] = [rules.RULE_NAMES["outside_availability"]]
    lead.run()
    assert errors(lead) == []
    words = " ".join(_text(m.value) for m in lead.markdown)
    assert f"outside {name}'s weekly hours" in words and "the hours you gave" not in words


def test_only_your_own_hours_are_said_to_you():
    staff = staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"))
    df = events(ev("AR - Morning Group", staff=["pat-ember"], event_id="a"),
                ev("Staff meeting", staff=["pat-ember"], event_type="meeting", code="", event_id="m"))
    snap = type("Snap", (), {"events": df, "staff": staff})()

    def as_(role: str, who: str = "Pat Ember") -> ui.Context:
        return ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(role=role, staff_name=who), date(2026, 12, 9))

    hit = {"rule_id": "outside_availability", "subject": "Pat Ember", "event_ids": ["a"]}
    assert conflicts._own(hit, as_(STAFF))
    assert conflicts._to_you(hit, as_(STAFF)) == (
        "Check you can do “AR - Morning Group”",
        "This lesson is outside the hours you gave. Update your weekly hours on My availability or tell your "
        "program manager.")
    # A meeting isn't a lesson.
    assert conflicts._to_you({**hit, "event_ids": ["m"]}, as_(STAFF))[1].startswith("This booking is outside")
    assert not conflicts._own(hit, as_(STAFF, "Sky Larch"))       # someone else's
    assert not conflicts._own(hit, as_(PM))                        # a planner's view
    assert not conflicts._own(hit, as_(STAFF, ""))                 # Roundup couldn't match them to a name
    assert not conflicts._own({**hit, "rule_id": "weekly_hours"}, as_(STAFF))


# ---------------------------------------------------------------------------
# Whose a hit is, and To do
# ---------------------------------------------------------------------------
def _hit(rule_id: str, day: date, ids: list[str], subject: str = "") -> dict:
    return {"key": f"{rule_id}-{day}-{'-'.join(ids)}", "rule_id": rule_id, "rule": rule_id.replace("_", " "),
            "date": day, "event_ids": ids, "subject": subject, "message": "", "recommendation": "",
            "request_only": False, "severity": "conflict", "approved_by": ""}


def test_yours_follows_who_answers_for_the_rule():
    staff = staff_df(person("pat", name="Pat Ember"), person("sky", name="Sky Larch", department="Equestrian"))
    df = events(ev("AR - Rec Group", staff=["pat"], event_id="rec"),
                ev("HR - Sample Ride", staff=["sky"], department="Equestrian", event_type="session", event_id="eq"))
    by_id = {e["event_id"]: e for e in df.to_dict("records")}
    rec = _hit("staff_double_booked", date(2026, 12, 9), ["rec"], "Pat Ember")
    eq = _hit("staff_double_booked", date(2026, 12, 9), ["eq"], "Sky Larch")
    room = _hit("room_double_booked", date(2026, 12, 9), ["rec"], "MPR1")
    hours = _hit("weekly_hours", date(2026, 12, 7), ["rec"], "Pat Ember")

    def yours(role, v, mine=()):
        return rulesettings.yours(role, v, rulesettings.hit_departments(v, by_id, staff), mine)
    assert rulesettings.hit_departments(rec, by_id, staff) == ["Recreation"]
    assert yours(PM, rec, REC) and not yours(PM, eq, REC) and yours(PM, eq)  # no programs picked: every program
    assert not yours(PM, room, REC) and not yours(PM, hours, REC)
    assert all(yours(LEAD, v) for v in (rec, eq, hours)) and not yours(LEAD, room)
    assert yours(LODGE, room) and not yours(LODGE, rec)
    assert not any(yours(GROUPS, v) for v in (rec, eq, room, hours))
    assert not any(yours(STAFF, v) for v in (rec, eq, room, hours))
    # Who the rest wait on, in words: the most first, with real plurals.
    words = conflicts._waiting_on([room, room, hours, eq], PM)
    assert words == "Lodge & operations (2), Leadership (1) and another program manager (1)"
    assert conflicts._waiting_on([eq, eq], LODGE) == "program managers (2)"
    assert conflicts._waiting_on([_hit("volunteer_unfilled", date(2026, 12, 9), ["rec"])], PM) == \
        "the volunteer team (1)"


def _todo_context(role: str, hits: list[dict], programs=()) -> ui.Context:
    """What Home hands todo.items (as tests/test_todo.py builds it): two Recreation groups in one room at once."""
    from types import SimpleNamespace

    from roundup import planning, store
    staff = staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"))
    df = events(ev("AR - Sky Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["sky-larch"],
                   rooms=["MPR1"], event_id="sky"),
                ev("AR - Afternoon Group", start="2026-12-17 10:00", end="2026-12-17 12:00",
                   staff=["pat-ember", "sky-larch"], rooms=["MPR1"], event_id="pm"))
    db = store.Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    plans = planning.Plans.from_store(db)
    snap = SimpleNamespace(events=planning.merge(df, plans, staff), staff=staff, mode="sample", window=(None, None))
    return ui.Context(snap, pd.DataFrame(hits, columns=rules.VIOLATION_COLUMNS), pd.DataFrame(),
                      ui.View(role=role, departments=list(programs)), date(2026, 12, 16), db, plans)


def test_to_do_counts_the_conflicts_that_are_yours_this_week():
    now = datetime(2026, 12, 16, 7, 0)
    hits = [_hit("staff_double_booked", date(2026, 12, 17), ["sky", "pm"], "Sky Larch"),
            _hit("room_double_booked", date(2026, 12, 17), ["sky", "pm"], "MPR1"),
            _hit("weekly_hours", date(2026, 12, 14), ["pm"], "Pat Ember")]

    def conflict_items(role, programs=()):
        found = todo.items(_todo_context(role, hits, programs), now=now)
        return [t.title for t in found if t.page == "conflicts"]
    assert conflict_items(PM, REC) == ["Decide 1 conflict this week"]  # not the room, nor the hours
    assert conflict_items(LEAD) == ["Decide on 1 exception only Leadership can approve", "Decide 1 conflict this week"]
    assert conflict_items(LODGE) == ["Fix 1 double-booked room this week"]
    assert conflict_items(GROUPS) == []  # Group reservations runs no rule: the room waits on Lodge & operations
