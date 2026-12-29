"""The volunteer team's Home opens on the urgent spots to sign off (owner answer 1, Dec 22, 2026: the volunteer
manager's Home shows what should be pushed out to everyone, each spot waiting for their final sign-off):
signoffs.to_sign_off and views/signoff.py, with Approve, Not now and Decline, on Home and Open needs' Volunteers tab.

Invented data only; the pages run in sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, needs, offers, planning, signoffs, store, ui
from roundup.views import answer, offer as offer_view, signoff, team_home

from .conftest import ev, events
from .test_offers import crew
from .test_pages import errors, run_page
from .test_todo import NOW, PM, TODAY, VOL, _button, _store, context, fresh

LEAD, VT = "Leadership", "Volunteer team"
TOMORROW = TODAY + timedelta(days=1)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)      # never the real time of day
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


def world() -> pd.DataFrame:
    """Wed Dec 16, 7:00 AM. Short of volunteers: a lesson in 3 days, one in 5 and one in 12; a draft tomorrow; a
    lesson that has started; and a lesson that needs nobody."""
    def lesson(title, start, end, eid, **kw):
        return ev(f"HR - {title}", start=start, end=end, event_type="session", staff=["sky-larch"], event_id=eid, **kw)
    return events(
        lesson("Sample Lesson", "2026-12-19 10:00", "2026-12-19 11:00", "lesson", notes="Volunteers: 2 needed"),
        lesson("Later Lesson", "2026-12-21 10:00", "2026-12-21 11:00", "later", notes="Volunteers: 1 needed"),
        lesson("Far Lesson", "2026-12-28 10:00", "2026-12-28 11:00", "far", notes="Volunteers: 1 needed"),
        lesson("Draft Lesson", "2026-12-17 10:00", "2026-12-17 11:00", "draft", notes="Volunteers: 1 needed",
               status="draft"),
        lesson("Early Lesson", "2026-12-16 06:00", "2026-12-16 09:00", "early", notes="Volunteers: 1 needed"),
        lesson("Full Lesson", "2026-12-18 10:00", "2026-12-18 11:00", "full"),
    )


def _spots(evs: pd.DataFrame, today=TODAY, now=NOW) -> pd.DataFrame:
    """The spots the Volunteers tab works out, plus a ski front-of-house shift (no booking: never offered)."""
    found = needs.volunteer_spots(evs, None, today, today + timedelta(days=14), now=now)
    ski = {**found.iloc[0].to_dict(), "event_id": "", "what": "Front of house: Greeter", "program": "Ski & Snowboard",
           "area": "front of house", "shift": "AM", "role": "Greeter"}
    return pd.concat([found, pd.DataFrame([ski])], ignore_index=True)


def listed(db, evs=None, today=TODAY, now=NOW) -> list[str]:
    evs = world() if evs is None else evs
    by_id = {e["event_id"]: e for e in evs.to_dict("records")}
    return [r["event_id"] for r in signoffs.to_sign_off(_spots(evs, today, now), planning.Plans.from_store(db), by_id,
                                                         today, now, needs.soon_days())]


# ---------------------------------------------------------------------------
# (g) What the volunteer team is asked to sign off (pure)
# ---------------------------------------------------------------------------
def test_waiting_asks_on_any_day_and_roundups_own_suggestions_within_the_soon_days():
    db = fresh()
    assert needs.soon_days() == 3
    # Nobody asked: only the spot short within 3 days, never the ski shift, the draft, the lesson that has started,
    # one past the 3 days or one that needs nobody.
    assert listed(db) == ["lesson"]
    # A program manager's ask is listed on any day; an ask on a lesson that needs nobody isn't.
    far = db.ask_to_offer(PM, "far", spots=3)
    db.ask_to_offer(LEAD, "full")
    found = {r["event_id"]: r for r in signoffs.to_sign_off(
        _spots(world()), planning.Plans.from_store(db), {e["event_id"]: e for e in world().to_dict("records")},
        TODAY, NOW, 3)}
    assert list(found) == ["lesson", "far"]  # soonest first
    assert (found["far"]["ask_id"], found["far"]["asked_by_role"], found["far"]["spots"]) == (far, PM, 1)  # as short
    assert (found["lesson"]["ask_id"], found["lesson"]["asked_by_role"], found["lesson"]["spots"]) == (None, "", 2)
    assert found["far"]["date"] == TODAY + timedelta(days=12)
    # One past the soon days is listed once someone asks for it.
    assert "later" not in listed(db)
    db.ask_to_offer(PM, "later")
    assert listed(db) == ["lesson", "later", "far"]


def test_not_now_sets_a_spot_aside_until_tomorrow_and_an_answered_spot_stays_off_the_list():
    db = fresh()
    db.set_aside(VT, "lesson", TODAY)
    assert "lesson" not in listed(db)
    assert "lesson" in listed(db, today=TOMORROW, now=NOW + timedelta(days=1))  # back the next day
    ask = db.ask_to_offer(PM, "later")
    db.set_aside(VT, "later", TODAY)
    assert "later" not in listed(db) and "later" in listed(db, today=TOMORROW, now=NOW + timedelta(days=1))
    # Declined: neither the ask nor a suggestion for it comes back.
    assert db.decline_ask(VT, ask) and "later" not in listed(db, today=TOMORROW, now=NOW + timedelta(days=1))
    # Offered to volunteers: off the list.
    db.sign_off(VT, "lesson", ["wren-vale"], spots=2)
    assert listed(db) == []
    # Asked again after a decline: the new ask stands.
    db.ask_to_offer(PM, "later")
    assert listed(db) == ["later"]


# ---------------------------------------------------------------------------
# (a), (b), (c), (d): the list and its buttons
# ---------------------------------------------------------------------------
@pytest.fixture
def said(monkeypatch):
    found = []
    monkeypatch.setattr(answer, "say", lambda ok, words, spot=None: found.append((ok, words, spot)))
    return found


def test_with_a_store_a_waiting_ask_and_a_suggestion_are_both_listed():
    db = fresh()
    db.ask_to_offer(PM, "far")
    ctx = context(db, VT, evs=world(), staff=crew())
    found = signoff.rows(ctx, TODAY, NOW)
    assert [(r["event_id"], r["asked_by_role"]) for r in found] == [("lesson", ""), ("far", PM)]
    assert signoff.asker_words(found[0], 3) == "Short within 3 days"
    assert signoff.asker_words(found[1], 3) == "Asked by a program manager"
    assert signoff.asker_words({"asked_by_role": LEAD}, 3) == "Asked by Leadership"
    # Its words: the urgent mark in the needs-people color (never red), counted volunteers, a role as the asker.
    html = signoff.row_html(ctx, found[1], ctx.by_id["far"], 2, 3)
    assert "rb-st rb-st-needs" in html and "Urgent" in html and "rb-st-no_instructor" not in html
    # Wave 20 (volunteer-spots): its seats ('0 of 1'), who asked by program; how many are free is on Approve.
    assert "rb-seats" in html and "Asked by the Recreation program manager" in html
    assert "free then" not in html and signoff.approve_label(2) == "Approve: offer to 2 volunteers"
    assert "Wren" not in html and "Rue" not in html
    assert " ·" not in html and "\u00a0·" in html  # no line starts with "·" (ui.keep_together)
    assert signoff.free_words(1) == "1 volunteer is free then" and signoff.free_words(0) == "No volunteers are free then."


def test_approve_offers_it_to_the_volunteers_free_then(said):
    db = fresh()
    ctx = context(db, VT, evs=world(), staff=crew())
    ids = signoff.free_ids(ctx, ctx.by_id["lesson"])
    assert sorted(ids) == ["rue-aster", "wren-vale"]
    signoff._approve(db, VT, "lesson", ids, 2, "HR - Sample Lesson, Sat Dec 19, 10:00 AM–11:00 AM", ("signoff-home", "k"))
    rows = db.rows("shift_offers")
    assert sorted(rows["staff_id"]) == ["rue-aster", "wren-vale"] and set(rows["offered_by_role"]) == {VT}
    assert set(rows["spots"]) == {2}
    [(ok, words, spot)] = said
    assert ok and words.startswith("Offered to 2 volunteers: HR - Sample Lesson") and spot == ("signoff-home", "k")
    assert "It's at the top of their Home now; the first to confirm gets it." in words
    assert "Wren" not in " ".join(db.rows("audit_log")["summary"])
    # Off the list now, and nobody is left to ask.
    ctx = context(db, VT, evs=world(), staff=crew())
    assert signoff.rows(ctx, TODAY, NOW) == [] and signoff.free_ids(ctx, ctx.by_id["lesson"]) == []


def test_not_now_and_decline_answer_without_a_reason(said):
    db = fresh()
    ask = db.ask_to_offer(PM, "far")
    signoff._later(db, VT, "lesson", TODAY, "HR - Sample Lesson, Sat Dec 19", ("signoff-home", "a"))
    signoff._decline(db, VT, ask, PM, "HR - Far Lesson, Mon Dec 28", ("signoff-home", "b"))
    assert [w for _, w, _ in said] == ["Set aside until tomorrow: HR - Sample Lesson, Sat Dec 19.",
                                       "Declined: HR - Far Lesson, Mon Dec 28. The program manager sees it on Open needs."]
    assert db.get("offer_asks", ask)["state"] == signoffs.DECLINED
    assert signoff.rows(context(db, VT, evs=world(), staff=crew()), TODAY, NOW) == []
    # offer.mine reads it too (Shifts you offered; a program manager's Home has none since Wave 23).
    pm = context(db, PM, programs=["Recreation"], evs=world(), staff=crew())
    [(b, e)] = offer_view.mine(pm)
    assert "The volunteer team declined it" in offer_view.offer_line(pm, b, e)
    # Answered already: said so, nothing written.
    signoff._decline(db, VT, ask, LEAD, "HR - Far Lesson, Mon Dec 28", ("signoff-home", "b"))
    assert said[-1][0] is False
    # Nothing in the store keeps a reason.
    assert not {"note", "reason"} & set(store.columns("offer_asks"))


# ---------------------------------------------------------------------------
# (h) The review's checks on the sign-off
# ---------------------------------------------------------------------------
def test_an_ask_whose_spot_is_filled_another_way_reads_filled_and_leaves_the_teams_list(monkeypatch):
    """views/offer.close_filled also visits the asks still waiting: a published assignment that fills the spot marks
    the ask filled (the program manager reads "Filled another way") and it leaves the volunteer team's list."""
    monkeypatch.setattr(ui, "load", lambda mode: (SimpleNamespace(events=world(), staff=crew()), None, None))
    db = fresh()
    ask = db.ask_to_offer(PM, "far")
    for vol in ("wren-vale",):
        db.add("assignments", PM, "A volunteer on the far lesson", event_id="far", kind="volunteer", value=vol,
               status="published", created_by_role=PM)
    assert offer_view.close_filled(db, VT, "sample") == 0  # no one's offer closed: the ask did
    assert db.get("offer_asks", ask)["state"] == signoffs.FILLED
    pm = context(db, PM, programs=["Recreation"], evs=world(), staff=crew())
    [(b, e)] = offer_view.mine(pm)
    assert b["state"] == "filled" and "Filled another way" in offer_view.offer_line(pm, b, e)
    assert "far" not in [r["event_id"] for r in signoff.rows(context(db, VT, evs=world(), staff=crew()), TODAY, NOW)]


def test_withdraw_is_drawn_only_where_the_store_allows_it(monkeypatch):
    drawn = []
    monkeypatch.setattr(ui, "action_button", lambda kind, label, key, spoken="", **kw: drawn.append(label))
    db = fresh()
    e = world().to_dict("records")[2]
    team = {"batch": "b1", "event_id": "far", "kind": "volunteers", "offered_by_role": VT, "open": ["wren-vale"]}
    for role in (PM, LEAD):
        offer_view.withdraw_button(context(db, role, evs=world(), staff=crew()), team, e, "k")
    assert drawn == []  # the volunteer team's offer is the team's to take back
    offer_view.withdraw_button(context(db, VT, evs=world(), staff=crew()), team, e, "k")
    assert drawn == ["Withdraw"]
    # An ask: the role that asked (or the team), never another.
    ask = {"ask": 1, "batch": "ask-1", "event_id": "far", "kind": "volunteers", "offered_by_role": LEAD, "open": [1]}
    offer_view.withdraw_button(context(db, PM, evs=world(), staff=crew()), ask, e, "k")
    assert drawn == ["Withdraw"]
    offer_view.withdraw_button(context(db, LEAD, evs=world(), staff=crew()), ask, e, "k")
    assert drawn == ["Withdraw", "Withdraw"]


# ---------------------------------------------------------------------------
# (e), (f) The pages
# ---------------------------------------------------------------------------
def _headings(at) -> list[str]:
    return [m.value for m in at.markdown if "rb-h2" in m.value or "rb-h3" in m.value]


def test_the_volunteer_teams_home_opens_on_the_urgent_spots_and_approve_sends_one_out(monkeypatch):
    at = run_page(monkeypatch, "home", VT)
    assert errors(at) == []
    heads = _headings(at)
    first = next(i for i, h in enumerate(heads) if "Urgent spots to offer (" in h)
    assert first == 0, heads  # the first section after the toolbar
    shown = " ".join(m.value for m in at.markdown)
    if "No urgent spots to offer." in shown:
        pytest.skip("The sample has no volunteer spot short within the soon days")
    assert "Roundup: short within 3 days" in shown and "Urgent" in shown
    assert not [b for b in at.button if str(b.key or "").endswith("-home-no")]  # suggestions have no Decline
    go = next((b for b in at.button if str(b.key or "").endswith("-home-ok") and not b.disabled), None)
    if go is None:
        pytest.skip("No sample spot with a volunteer free then")
    assert [b.label for b in at.button if b.key == go.key.replace("-ok", "-later")] == ["Not now"]
    # Home shows the soonest few and sends the rest to the Volunteers tab, which lists them all.
    n = int(next(h for h in heads if "Urgent spots to offer (" in h).split("(")[1].split(")")[0])
    shown_rows = [b for b in at.button if str(b.key or "").endswith("-home-ok")]
    assert len(shown_rows) == min(n, signoff.HOME_SHOWN)
    more = [pl.proto.label for pl in at.get("page_link") if pl.proto.label.endswith("more on Open needs")
            and pl.proto.icon != team_home.MORE_ICON]  # the coverage board's own link has its own icon
    assert more == ([f"{n - signoff.HOME_SHOWN} more on Open needs"] if n > signoff.HOME_SHOWN else [])
    go.click().run()
    assert errors(at) == []
    shown = " ".join(m.value for m in at.markdown)
    assert "Offered to " in shown and "at the top of their Home now; the first to confirm gets it." in shown
    db = _store(at)
    assert set(db.rows("shift_offers")["offered_by_role"]) == {VT}
    assert set(db.rows("offer_asks")["state"]) == {signoffs.OFFERED}


def test_a_program_managers_ask_reaches_the_team_who_may_decline_it(monkeypatch, sample_snapshot):
    from .test_signoff import _volunteer_spot
    e, _ = _volunteer_spot(sample_snapshot)
    if e is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    eid = str(e["event_id"])
    progs = {"programs": C.DEPARTMENT_CALENDARS[e["department"]]}
    pm = run_page(monkeypatch, "needs", PM, {**progs, "offer": eid})
    db = _store(pm)
    db.ask_to_offer(PM, eid)
    team = run_page(monkeypatch, "home", VT)
    assert errors(team) == [] and _store(team) is db
    assert f"Asked by the {e['department']} program manager" in " ".join(m.value for m in team.markdown)
    no = next(b for b in team.button if str(b.key or "").endswith("-home-no"))
    assert no.label == "Decline"
    no.click().run()
    assert errors(team) == []
    assert "The program manager sees it on Open needs." in " ".join(m.value for m in team.markdown)
    # The program manager reads it where they asked (Wave 23: their Home has no Shifts you offered): Open needs'
    # offer pop-up for that booking (a new run: the page a test runs is the last one run_page named).
    pm = run_page(monkeypatch, "needs", PM, {**progs, "offer": eid})
    assert errors(pm) == [] and _store(pm) is db
    assert "The volunteer team declined it" in " ".join(m.value for m in pm.markdown)


def test_only_the_volunteer_team_sees_the_panel_on_home_and_the_volunteers_tab(monkeypatch):
    for role in (PM, LEAD, "Lodge & operations", VOL):
        at = run_page(monkeypatch, "home", role)
        assert errors(at) == [], role
        assert "Urgent spots to offer" not in " ".join(m.value for m in at.markdown), role
    team = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    assert errors(team) == []
    heads = _headings(team)
    urgent = next(i for i, h in enumerate(heads) if "Urgent spots to offer (" in h)
    assert urgent < next(i for i, h in enumerate(heads) if "Volunteer spots to fill" in h)
    n = int(heads[urgent].split("(")[1].split(")")[0])
    assert len([b for b in team.button if str(b.key or "").endswith("-needs-ok")]) == n  # every one here
    for role in (PM, LEAD):
        at = run_page(monkeypatch, "needs", role, {"tab": "volunteers"})
        assert errors(at) == [] and "Urgent spots to offer" not in " ".join(m.value for m in at.markdown), role


def test_the_coverage_board_follows_the_urgent_spots_on_the_volunteer_teams_home(monkeypatch):
    """Urgent spots to offer still comes first on the team's Home; the coverage board follows it (Wave 23: no To do
    after it)."""
    at = run_page(monkeypatch, "home", VT)
    assert errors(at) == []
    heads = _headings(at)
    urgent = next(i for i, h in enumerate(heads) if "Urgent spots to offer (" in h)
    board = next(i for i, h in enumerate(heads) if ">Volunteer coverage<" in h)
    assert urgent == 0 and urgent < board, heads
    assert not [h for h in heads if ">To do<" in h], heads
    assert set(at.session_state[team_home.SOON_KEY]) == set(team_home.seats.SOON_FIRST)  # How soon: Today, Tomorrow
    assert team_home.NEVER_NAMED in [c.value for c in at.caption]
    for role in (PM, LEAD, "Lodge & operations"):
        other = run_page(monkeypatch, "home", role)
        assert errors(other) == [] and ">Volunteer coverage<" not in " ".join(m.value for m in other.markdown), role
