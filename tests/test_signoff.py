"""The volunteer team signs off every volunteer offer (owner answer 1, Dec 22, 2026): volunteers see only the urgent
spots the volunteer team sends out, so a program manager's or Leadership's offer of a volunteer spot is an ask that
waits for the team (store table offer_asks, store.Store.ask_to_offer; roundup/signoffs.py), and the team's yes
(store.Store.sign_off) is what sends it out. Instructor and staff offers don't change.

Invented data only; the pages run in sample mode with data/raw/ pointed at an empty folder, and a real-mode store is
opened in a temporary folder, never data/raw/."""
from __future__ import annotations

import sqlite3
from datetime import timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, offers, planning, rules, signoffs, store, ui
from roundup.store import NotAllowed, Store

from .test_offers import ctx_for, picks
from .test_pages import errors, open_as, run_page
from .test_store_rights import OLD_TABLES
from .test_todo import NOW, PM, STAFF, TODAY, VOL, _button, _store, fresh

LEAD, VT = "Leadership", "Volunteer team"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)      # never the real time of day
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


# ---------------------------------------------------------------------------
# (a) Only the volunteer team sends a volunteer spot out; other offers don't change
# ---------------------------------------------------------------------------
def test_a_program_managers_or_leaderships_volunteer_offer_is_refused_and_other_offers_work_as_before():
    db = fresh()
    for role in (PM, LEAD):
        assert store.can_offer(role, "volunteers") and store.needs_sign_off(role, "volunteers")
        with pytest.raises(NotAllowed, match="Ask the volunteer team to offer it"):
            db.offer_shift(role, "lesson", "volunteers", ["wren-vale"])
        assert not store.needs_sign_off(role, "instructor") and not store.needs_sign_off(role, "staff")
    assert db.rows("shift_offers").empty and db.rows("audit_log").empty  # refused before anything is written
    assert db.offer_shift(PM, "open", "staff", ["sky-larch"])
    assert db.offer_shift(LEAD, "pat", "instructor", ["ash-cedar"])
    # The volunteer team's own offer is its yes.
    assert not store.needs_sign_off(VT, "volunteers") and db.offer_shift(VT, "lesson", "volunteers", ["wren-vale"])
    assert set(db.rows("shift_offers")["offered_by_role"]) == {PM, LEAD, VT}
    assert [r for r in store.RIGHTS if store.can(r, "sign_off")] == [VT]  # the team's right, nobody else's
    for role in (STAFF, VOL, "Lodge & operations", "Group reservations"):
        assert not store.needs_sign_off(role, "volunteers"), role  # they can't offer at all


# ---------------------------------------------------------------------------
# (b) An ask waits for the team; its yes sends the spot out
# ---------------------------------------------------------------------------
def test_an_ask_waits_for_the_volunteer_team_and_its_yes_sends_the_spot_out():
    db = fresh()
    ask = db.ask_to_offer(PM, "lesson", summary="Asked the volunteer team to offer HR - Sample Lesson")
    [row] = db.rows("offer_asks").to_dict("records")
    assert (row["event_id"], row["kind"], row["spots"], row["asked_by_role"], row["state"]) == \
        ("lesson", "volunteers", 1, PM, signoffs.WAITING)
    assert db.rows("shift_offers").empty
    # One ask per booking: asking again (Leadership too) adds its spots to it.
    assert db.ask_to_offer(LEAD, "lesson") == ask
    row = db.get("offer_asks", ask)
    assert int(row["spots"]) == 2 and row["asked_by_role"] == PM and len(db.rows("offer_asks")) == 1
    assert list(db.rows("audit_log")["action"]) == ["asked", "asked"]
    for role in (VT, STAFF, VOL, "Lodge & operations"):  # the team offers; the rest can't offer at all
        with pytest.raises(NotAllowed):
            db.ask_to_offer(role, "lesson")
    # Nobody is asked to pick it up until the team says yes.
    assert offers.for_person(planning.Plans.from_store(db), "wren-vale").empty and not picks(db, VOL, "wren-vale")
    assert offers.open_event_ids(planning.Plans.from_store(db)) == set()  # the TV board tags nothing yet
    for role in (PM, LEAD):
        with pytest.raises(NotAllowed):
            db.sign_off(role, "lesson", ["wren-vale"])
    assert db.rows("shift_offers").empty
    # The team's yes: offered by the volunteer team, and the ask is marked offered, with the offer's key.
    batch = db.sign_off(VT, "lesson", ["wren-vale", "rue-aster"], spots=2,
                        summary="Offered HR - Sample Lesson, Sat Dec 19 to 2 people")
    rows = db.rows("shift_offers")
    assert batch and set(rows["batch"]) == {batch} and set(rows["offered_by_role"]) == {VT}
    row = db.get("offer_asks", ask)
    assert (row["state"], row["batch"], row["decided_by_role"]) == (signoffs.OFFERED, batch, VT)
    assert len(offers.for_person(planning.Plans.from_store(db), "wren-vale")) == 1
    [t] = picks(db, VOL, "wren-vale")
    assert t.title == "Pick up Sample Lesson"  # the title as Home says it (words.title drops the unknown "HR")
    assert offers.open_event_ids(planning.Plans.from_store(db)) == {"lesson"}
    # Everyone given already asked: nothing more is written.
    assert db.sign_off(VT, "lesson", ["wren-vale"]) == "" and len(db.rows("shift_offers")) == 2
    # A spot Roundup suggested (nobody asked) that the team sends out keeps a row of its own, asked by nobody.
    other = db.sign_off(VT, "open", ["wren-vale"])
    [suggested] = db.rows("offer_asks", event_id="open").to_dict("records")
    assert (signoffs.asker(suggested), suggested["state"], suggested["batch"]) == ("", signoffs.OFFERED, other)
    # No line of the log names a volunteer.
    said = " ".join(db.rows("audit_log")["summary"].astype(str))
    assert "Wren" not in said and "Rue" not in said and "wren-vale" not in said


# ---------------------------------------------------------------------------
# (c) Not now, Decline, Withdraw; withdrawing the team's offer; filled another way
# ---------------------------------------------------------------------------
def test_set_aside_holds_for_its_own_day_and_only_the_asker_or_the_team_answers_an_ask():
    db = fresh()
    ask = db.ask_to_offer(PM, "lesson")
    for role in (PM, LEAD, STAFF):
        with pytest.raises(NotAllowed):
            db.set_aside(role, "lesson", TODAY)
    assert db.set_aside(VT, "lesson", TODAY) == ask  # "Not now", for today
    row = db.get("offer_asks", ask)
    assert signoffs.state(row, TODAY) == signoffs.SET_ASIDE
    assert signoffs.state(row, TODAY + timedelta(days=1)) == signoffs.WAITING  # the next day it waits again
    assert signoffs.state(row, TODAY - timedelta(days=1)) == signoffs.WAITING
    assert signoffs.words({**row, "state": signoffs.state(row, TODAY)}) == "Set aside for today by the volunteer team"
    assert signoffs.words({**row, "state": signoffs.state(row, TODAY + timedelta(days=1))}) == \
        "Asked · waiting for the volunteer team"
    # A suggestion set aside is a row of its own, asked by nobody.
    aside = db.set_aside(VT, "open", TODAY.isoformat())
    assert aside != ask and signoffs.asker(db.get("offer_asks", aside)) == ""
    # Decline is the team's; Withdraw the asker's or the team's; nobody else answers an ask.
    for role in (PM, LEAD, STAFF, VOL):
        with pytest.raises(NotAllowed):
            db.decline_ask(role, ask)
    for role in (LEAD, "Lodge & operations", STAFF, VOL):
        with pytest.raises(NotAllowed):
            db.withdraw_ask(role, ask)
    assert db.withdraw_ask(PM, ask) and db.get("offer_asks", ask)["state"] == signoffs.WITHDRAWN
    assert not db.withdraw_ask(PM, ask)  # nothing left to take back
    again = db.ask_to_offer(PM, "lesson")
    assert again != ask and db.decline_ask(VT, again) and db.get("offer_asks", again)["state"] == signoffs.DECLINED
    assert not db.withdraw_ask(PM, again) and not db.decline_ask(VT, again)  # answered already
    third = db.ask_to_offer(LEAD, "lesson")
    assert db.withdraw_ask(VT, third)  # the team may take one back too
    assert {"asked", "set aside", "declined", "withdrawn"} <= set(db.rows("audit_log")["action"])
    # The team's offer of a volunteer spot: only the team takes it back, never the program manager who asked.
    batch = db.sign_off(VT, "lesson", ["wren-vale"])
    for role in (PM, LEAD):
        with pytest.raises(NotAllowed, match="volunteer team"):
            db.withdraw_offer(role, batch)
    assert db.withdraw_offer(VT, batch) == 1
    staff_batch = db.offer_shift(PM, "open", "staff", ["sky-larch"])  # anything else as before
    assert db.withdraw_offer(LEAD, staff_batch) == 1
    # Filled another way: a waiting ask is filled too.
    fourth = db.ask_to_offer(PM, "lesson")
    db.close_filled_offers(VOL, "lesson", "volunteers",
                           "Closed the offer of HR - Sample Lesson: it was filled another way")
    assert db.get("offer_asks", fourth)["state"] == signoffs.FILLED
    assert db.rows("audit_log").iloc[-1]["summary"] == \
        "Closed the ask to offer HR - Sample Lesson: it was filled another way"


def test_the_managers_list_says_where_each_ask_stands_and_withdraws_only_its_own():
    """Home's "Shifts you offered" (offer.mine, offer_line): an ask waiting has Withdraw; once the team says yes it
    is the team's offer, which the manager can't take back; a declined one says so."""
    from roundup.views import offer as offer_view
    db = fresh()
    ask = db.ask_to_offer(PM, "lesson")
    ctx = ctx_for(db, PM)
    [(b, ev)] = offer_view.mine(ctx)
    assert (b["ask"], b["batch"], b["state"], b["open"]) == (ask, f"ask-{ask}", "asked", [ask])
    assert "Asked · waiting for the volunteer team" in offer_view.offer_line(ctx, b, ev)
    db.set_aside(VT, "lesson", TODAY)
    [(b, ev)] = offer_view.mine(ctx_for(db, PM))
    assert b["state"] == "set_aside" and b["open"] == [ask]
    batch = db.sign_off(VT, "lesson", ["wren-vale", "rue-aster"])
    ctx = ctx_for(db, PM)
    [(b, ev)] = offer_view.mine(ctx)
    assert (b["ask"], b["batch"], b["open"]) == (ask, batch, [])  # the team's offer: nothing to withdraw
    assert "Offered to 2 volunteers by the volunteer team · waiting" in offer_view.offer_line(ctx, b, ev)
    assert offer_view.mine(ctx_for(db, VT))[0][0]["open"]  # the team withdraws its own
    declined = db.ask_to_offer(LEAD, "open")
    db.decline_ask(VT, declined)
    lead = ctx_for(db, LEAD)
    [(b, ev)] = [x for x in offer_view.mine(lead) if x[0]["event_id"] == "open"]
    assert b["state"] == "declined" and b["open"] == []
    assert "The volunteer team declined it" in offer_view.offer_line(lead, b, ev)


# ---------------------------------------------------------------------------
# (d) The pages: a program manager asks, Home says so, and the team's yes sends it out
# ---------------------------------------------------------------------------
def _volunteer_spot(sample: data.Snapshot):
    """A sample booking still to come whose only open need is volunteers, as a program manager sees it (not a
    draft), with a volunteer free then: (booking, the volunteer)."""
    db = Store.open("sample")
    published = planning.Plans.from_store(db).published_only()
    merged = rules.active(planning.merge(sample.events, published, sample.staff))
    planned = planning.merge(sample.events, planning.Plans.from_store(db), sample.staff).set_index("event_id")
    later = merged[merged["start"] > pd.Timestamp(NOW) + pd.Timedelta(hours=2)]
    for e in later.sort_values(["start", "title"]).to_dict("records"):
        if [k for k, _ in offers.offerable(e)] != ["volunteers"] or e["event_id"] not in planned.index:
            continue
        if offers.is_draft(planned.loc[e["event_id"]].to_dict() | {"event_id": e["event_id"]}):
            continue
        pool = offers.who_could_take(merged, sample.staff, e, "volunteers", published)
        if not pool.empty:
            return e, str(pool.iloc[0]["staff_id"])
    return None, ""


def _all_todo(at) -> None:
    if _button(at, "-pick") is None and _button(at, "home_todo_more") is not None:
        _button(at, "home_todo_more").click().run()


def test_a_program_manager_asks_the_team_on_open_needs_and_only_its_yes_reaches_a_volunteer(monkeypatch,
                                                                                             sample_snapshot):
    ev, vol = _volunteer_spot(sample_snapshot)
    if ev is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    eid = str(ev["event_id"])
    progs = {"programs": C.DEPARTMENT_CALENDARS[ev["department"]]}
    at = run_page(monkeypatch, "needs", PM, {**progs, "offer": eid})  # Details' "Ask the volunteer team to offer it"
    assert errors(at) == [] and at.session_state["needs_cover"]["kind"] == "volunteers"
    ask = _button(at, "-ask")
    assert ask is not None and ask.label == store.ASK_TEAM and _button(at, "-go") is None
    shown = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])
    assert "The volunteer team decides which spots go out to volunteers" in shown
    ask.click().run()
    assert errors(at) == []
    db = _store(at)
    assert db.rows("shift_offers").empty
    [row] = db.rows("offer_asks").to_dict("records")
    assert (row["event_id"], row["state"], row["asked_by_role"]) == (eid, signoffs.WAITING, PM)
    assert _button(at, "-ask-wd") is not None and _button(at, "-ask") is None  # waiting: Withdraw the ask instead
    # Its pop-up, opened again, says where the ask stands, with Withdraw the ask (a program manager's Home has no
    # "Shifts you offered" since Wave 23).
    at.query_params["offer"] = eid
    at.run()
    assert errors(at) == []
    shown = " ".join(m.value for m in at.markdown)
    assert "Asked · waiting for the volunteer team" in shown
    assert [b.label for b in at.button if str(b.key or "").endswith("-ask-wd")] == ["Withdraw the ask"]
    # A volunteer free then sees nothing new.
    volunteer = open_as(monkeypatch, "home", VOL, view_volunteer=vol)
    _all_todo(volunteer)
    assert errors(volunteer) == [] and _button(volunteer, "-pick") is None
    # The volunteer team says yes: it reaches the volunteer, and the pop-up says the team offered it, with nothing
    # to withdraw (a new run: the page a test runs is the last one run_page or open_as named).
    db.sign_off(VT, eid, [vol])
    volunteer.run()
    _all_todo(volunteer)
    assert errors(volunteer) == [] and _button(volunteer, "-pick") is not None
    at = run_page(monkeypatch, "needs", PM, {**progs, "offer": eid})
    assert errors(at) == []
    shown = " ".join(m.value for m in at.markdown)
    assert "Offered to 1 volunteer by the volunteer team" in shown and "Asked · waiting" not in shown
    assert not [b for b in at.button if str(b.key or "").endswith("-wd") or "Withdraw" in str(b.label)]


def test_the_volunteer_team_still_offers_a_spot_itself_from_open_needs(monkeypatch, sample_snapshot):
    ev, vol = _volunteer_spot(sample_snapshot)
    if ev is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    eid = str(ev["event_id"])
    at = run_page(monkeypatch, "needs", VT, {"offer": eid})
    assert errors(at) == [] and _button(at, "-ask") is None
    go = _button(at, "-go")
    assert go is not None and go.label.startswith("Offer it to ")
    go.click().run()
    assert errors(at) == []
    db = _store(at)
    assert set(db.rows("shift_offers")["offered_by_role"]) == {VT}
    [row] = db.rows("offer_asks").to_dict("records")  # its yes is on record, asked by nobody
    assert (row["event_id"], row["state"], signoffs.asker(row)) == (eid, signoffs.OFFERED, "")


def test_details_asks_the_volunteer_team_for_a_program_manager_and_offers_for_the_team(monkeypatch, sample_snapshot):
    from urllib.parse import parse_qs
    ev, _ = _volunteer_spot(sample_snapshot)
    if ev is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    eid = str(ev["event_id"])
    opened = {"_rb_dialog": {"ids": [eid], "page": "home", "heading": ""}}
    texts = {}
    for role, words in ((PM, store.ASK_TEAM), (LEAD, store.ASK_TEAM), (VT, "Offer this shift to volunteers")):
        at = open_as(monkeypatch, "home", role, **opened)
        assert errors(at) == [], role
        links = [pl.proto.label for pl in at.get("page_link")
                 if parse_qs(pl.proto.query_string).get("offer") == [eid]]
        assert links == [words], role
        texts[role] = " ".join(m.value for m in at.markdown)
    # How to fix: the volunteer team fills spots in HandsOn Connect, or sends the urgent ones out on Home.
    assert "or offers the urgent ones to volunteers free then, who pick them up on Home." in texts[PM]


def test_the_volunteers_tab_says_ask_the_volunteer_team_to_a_program_manager(monkeypatch, sample_snapshot):
    # Wave 20 (volunteer-spots): each row of the one list has its own next step; the "Offer a spot" picker is gone.
    ev, _ = _volunteer_spot(sample_snapshot)
    if ev is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    at = run_page(monkeypatch, "needs", PM, {"programs": C.DEPARTMENT_CALENDARS[ev["department"]],
                                             "tab": "volunteers"})
    assert errors(at) == []
    if _button(at, "needs_vol_all") is not None:  # How soon opens on Today and Tomorrow: every row
        _button(at, "needs_vol_all").click().run()
    assert errors(at) == []
    assert not [s for s in at.selectbox if s.key in ("needs_vol_day", "needs_vol_pick")]
    key = f"needs-vol-ask-{ui.wkey(str(ev['event_id']))}"
    assert _button(at, key).label == "Ask the volunteer team"
    assert at.session_state["_rb_btn_names"][key].startswith("Ask the volunteer team to offer ")
    team = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    assert errors(team) == []
    if _button(team, "needs_vol_all") is not None:
        _button(team, "needs_vol_all").click().run()
    assert errors(team) == []
    assert not [s for s in team.selectbox if s.key in ("needs_vol_day", "needs_vol_pick")]
    steps = [b.label for b in team.button if str(b.key or "").startswith(("needs-vol-offer-", "needs-vol-up-"))]
    shown = " ".join(m.value for m in team.markdown)
    # Each booking's own step: Offer it, or "See Urgent spots to offer" for one that list above holds.
    assert set(steps) <= {"Offer it"} | {b for b in steps if b.startswith("Offer it to ")}
    assert steps or "See Urgent spots to offer" in shown


# ---------------------------------------------------------------------------
# (e) A store file from before the sign-off opens with the new table; its offers stay open
# ---------------------------------------------------------------------------
def _old_shift_offers() -> str:
    """shift_offers as the store made it before this wave (its shape didn't change)."""
    _, cols = store.TABLES["shift_offers"]
    body = ", ".join(["id INTEGER PRIMARY KEY", *(f"{name} {kind}" for name, kind, _ in cols),
                      "created_at TEXT NOT NULL"])
    return f"CREATE TABLE shift_offers ({body})"


def test_an_older_store_file_opens_with_the_asks_table_and_its_offers_stay_open(tmp_path):
    conn = sqlite3.connect(tmp_path / store.DB_FILE)
    for sql in (*OLD_TABLES, _old_shift_offers()):
        conn.execute(sql)
    conn.execute("INSERT INTO meta VALUES ('version', '7')")
    conn.execute("INSERT INTO shift_offers (batch, event_id, kind, spots, staff_id, status, offered_by_role, "
                 "created_at) VALUES ('old1', 'lesson', 'volunteers', 1, 'wren-vale', 'open', ?, "
                 "'2026-12-08T09:00:00')", (PM,))
    conn.commit()
    conn.close()
    db = Store.open("real", tmp_path)
    tables = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "offer_asks" in tables and db.rows("offer_asks").empty
    assert list(db.rows("offer_asks").columns) == signoffs.COLUMNS == store.columns("offer_asks")
    plans = planning.Plans.from_store(db)
    assert plans.offer_asks.empty and offers.open_event_ids(plans) == {"lesson"}  # made before: counts as sent
    before = db.fingerprint()
    assert db.ask_to_offer(PM, "pat")
    assert db.fingerprint() != before and len(planning.Plans.from_store(db).offer_asks) == 1
    assert db.withdraw_offer(PM, "old1") == 1  # a manager's offer from before stays theirs to take back
    again = Store.open("real", tmp_path)  # opened again: nothing moves twice
    assert len(again.rows("offer_asks")) == 1
