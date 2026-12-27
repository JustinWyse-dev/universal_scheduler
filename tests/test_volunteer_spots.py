"""Open needs' Volunteers tab as the volunteer team's working list (Wave 20, volunteer-spots): the urgent spots to sign
off first, Approve saying how many volunteers it goes to and who asked; then how soon the open spots are; then every
program's short spots in one list as seats, grouped by day, each with where it stands and the reader's next step; and
the offer pop-up's done lines with Withdraw beside them. Volunteers are counted, never named.
Invented data only: the pages run on the invented sample with data/raw/ pointed at an empty folder and the clock
pinned to 7 AM on Wednesday, December 16, 2026."""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, needs, offers, people, planning, rules, seats, signoffs, store, ui
from roundup.views import needs as needs_view
from roundup.views import offer as offer_view
from roundup.views import signoff

from .conftest import ev, events
from .test_pages import errors, run_page
from .test_todo import NOW, TODAY

PM, LEAD, VT, STAFF = "Program manager", "Leadership", "Volunteer team", "Staff member"
EQ = "Equestrian"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)      # never the real time of day
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


def _tab(at, label: str = "Volunteers"):
    return next(t for t in at.tabs if t.label == label)


def _walk(node):
    yield node
    for child in getattr(node, "children", {}).values():
        yield from _walk(child)


def _texts(node) -> list[str]:
    """Every markdown and caption under a node, in order, without its HTML tags."""
    out = []
    for n in _walk(node):
        if type(n).__name__ in ("Markdown", "Caption"):
            words = html.unescape(re.sub(r"<[^>]+>", " ", str(n.value)))
            out.append(re.sub(r"[\u2060\u200b]", "", words.replace("\u00a0", " ")))  # keep_together's joins
    return out


def _buttons(node) -> list:
    return [n for n in _walk(node) if type(n).__name__ == "Button"]


def _labels(node) -> str:
    """The buttons' labels, with keep_together's no-break spaces read as spaces."""
    return " ".join(str(b.label).replace("\u00a0", " ") for b in _buttons(node))


def _store(at):
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


# ---------------------------------------------------------------------------
# (a) The volunteer team's tab starts with the urgent spots, and Approve says how many it goes to
# ---------------------------------------------------------------------------
def test_the_volunteer_teams_tab_starts_with_urgent_spots_and_approve_says_how_many():
    assert signoff.approve_label(12) == "Approve: offer to 12 volunteers"
    assert signoff.approve_label(1) == "Approve: offer to 1 volunteer"
    assert signoff.approve_label(0) == "Approve: no volunteer is free then"


def test_on_the_page_the_urgent_spots_come_first_with_their_counts(monkeypatch):
    at = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    assert errors(at) == []
    texts = [t.strip() for t in _texts(_tab(at)) if t.strip()]
    assert texts[0].startswith("Urgent spots to offer ("), texts[:3]
    oks = [b for b in _buttons(_tab(at)) if str(b.key or "").endswith("-needs-ok")]
    assert oks, "the sample has urgent spots to sign off"
    for b in oks:
        assert re.fullmatch(r"Approve: offer to \d+ volunteers?", b.label) or (
            b.label == "Approve: no volunteer is free then" and b.disabled), b.label
    # Then how soon, then the one list.
    flat = " ".join(texts)
    assert flat.index("Urgent spots to offer (") < flat.index("Volunteer spots to fill") < flat.index("spots short on")


# ---------------------------------------------------------------------------
# (b) Who asked
# ---------------------------------------------------------------------------
def test_who_asked_names_the_program_managers_program_or_says_why_roundup_lists_it():
    lesson = {"department": EQ, "program_code": ""}
    assert signoffs.asker_words({"asked_by_role": PM}, lesson, 3) == "Asked by the Equestrian program manager"
    assert signoffs.asker_words({"asked_by_role": PM}, None, 3) == "Asked by a program manager"
    assert signoffs.asker_words({"asked_by_role": LEAD}, lesson, 3) == "Asked by Leadership"
    assert signoffs.asker_words({"asked_by_role": ""}, lesson, 3) == "Roundup: short within 3 days"
    assert signoffs.asker_words({"asked_by_role": None}, lesson, 1) == "Roundup: short within 1 day"
    # A booking with no department: its program code in words.
    assert signoffs.asker_words({"asked_by_role": PM}, {"department": "", "program_code": "IC"}, 3) == \
        "Asked by the Indoor Climbing program manager"


def test_an_equestrian_ask_reads_as_the_equestrian_program_managers_on_the_teams_tab(monkeypatch, sample_snapshot):
    from .test_signoff import _volunteer_spot
    e, _ = _volunteer_spot(sample_snapshot)
    if e is None or e["department"] != EQ:
        pytest.skip("No sample Equestrian booking short of volunteers with a volunteer free then")
    team = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    _store(team).ask_to_offer(PM, str(e["event_id"]))
    team.run()
    assert errors(team) == []
    shown = " ".join(_texts(_tab(team)))
    assert "Asked by the Equestrian program manager" in shown
    assert "Asked by a program manager" not in shown


# ---------------------------------------------------------------------------
# (c) How soon adds up to the spots listed
# ---------------------------------------------------------------------------
def _row(day: date, have: int, need: int, state: str = seats.OPEN, eid: str = "x") -> dict:
    t = pd.Timestamp(datetime.combine(day, datetime.min.time())) + pd.Timedelta(hours=15)
    return {"date": day, "have": have, "need": need, "state": state, "event_id": eid, "start": t, "end": t,
            "what": "", "program": EQ, "shift": "", "area": "", "role": ""}


def test_how_soon_counts_spots_and_adds_up_to_the_spots_listed():
    rows_ = [_row(TODAY, 0, 2), _row(date(2026, 12, 17), 1, 3), _row(date(2026, 12, 20), 0, 1),
             _row(date(2026, 12, 28), 2, 2, seats.FILLED), _row(date(2026, 12, 29), 0, 4)]
    found = needs_view.how_soon_of(rows_, NOW)
    assert found == {"Today": 2, "Tomorrow": 2, "In 2 to 7 days": 1, "Later": 4}
    assert sum(found.values()) == sum(seats.open_of(r) for r in rows_) == 9
    assert needs_view.short_words(rows_) == "! 9 spots short on 4 bookings"
    assert needs_view.short_words([_row(TODAY, 2, 2, seats.FILLED)]) == ""


def test_on_the_page_how_soon_adds_up_to_the_seats_listed(monkeypatch):
    at = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    assert errors(at) == []
    next(b for b in _buttons(_tab(at)) if b.key == "needs_vol_all").click().run()
    assert errors(at) == []
    counts = {k: int(n) for k, n in re.findall(r"(Today|Tomorrow|In 2 to 7 days|Later) (\d+)",
                                                at.pills(key=needs_view.VOL_SOON).proto.help)}
    assert set(counts) == set(seats.SOON)
    # The list's rows draw their seats on their own ('0 of 1'); the urgent spots above carry theirs in their words.
    listed = [tuple(map(int, m)) for n in _walk(_tab(at)) if type(n).__name__ == "Markdown"
              and str(n.value).startswith("<div class='rb-seats-row'>")
              for m in re.findall(r"aria-hidden='true'>(\d+) of (\d+)<", str(n.value))]
    assert listed and sum(counts.values()) == sum(need - have for have, need in listed)


# ---------------------------------------------------------------------------
# (d) One list: Equestrian, Recreation and a ski front-of-house shift, each with its program
# ---------------------------------------------------------------------------
def _ski_sheet() -> pd.DataFrame:
    return pd.DataFrame([{"date": date(2026, 12, 17), "area": "front of house", "shift": "AM", "role": "Check-in desk",
                          "needed": 2, "filled": 1}])


def _fake_ctx(evs: pd.DataFrame, ski=None):
    """What spot_rows reads from a page's Context: the snapshot, the bookings by id, the plans and the roster."""
    return SimpleNamespace(snap=SimpleNamespace(events=evs, ski_volunteers=ski, mode="sample"), default_day=TODAY,
                           fold_ski=lambda df: df, plans=SimpleNamespace(shift_offers=None, offer_asks=None),
                           roster=None, by_id={str(e["event_id"]): e for e in evs.to_dict("records")})


def test_one_list_holds_every_programs_spots_each_with_its_program():
    df = events(
        ev("Private lesson · C.D.", source="equestrian_schedule", department=EQ, event_type="session",
           start="2026-12-17 15:00", end="2026-12-17 15:50", notes="Volunteers: 2 needed", event_id="eq"),
        ev("AR - Helpers", start="2026-12-18 08:00", end="2026-12-18 11:00", notes="Volunteers: 1 needed",
           event_id="ar"))
    found = needs_view.spot_rows(_fake_ctx(df, _ski_sheet()), TODAY, date(2026, 12, 29), None, NOW)
    what = [r["what"] for r in found]
    assert what == ["Ski front of house \u00b7 Check-in desk", "Equestrian \u00b7 Private lesson \u00b7 C.D.",
                    "Recreation \u00b7 Archery \u00b7 Helpers"]
    assert [(r["have"], r["need"]) for r in found] == [(1, 2), (0, 2), (0, 1)]
    # Grouped by day: the ski shift and the lesson on Thursday, the Recreation booking on Friday.
    assert [r["date"].day for r in found] == [17, 17, 18]
    # A program picked: only its spots.
    assert [r["event_id"] for r in needs_view.spot_rows(_fake_ctx(df, _ski_sheet()), TODAY, date(2026, 12, 29),
                                                        ["Recreation"], NOW)] == ["ar"]


def test_the_ski_shifts_are_in_the_one_list_and_no_second_note_says_so(monkeypatch):
    for role in (VT, PM):
        at = run_page(monkeypatch, "needs", role)
        assert errors(at) == [], role
        if role == PM:
            at.selectbox(key="needs_dept").set_value("All programs").run()
            assert errors(at) == []
        shown = " ".join(_texts(at.main))
        assert "ski volunteer spot" not in shown, role
    team = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    next(b for b in _buttons(_tab(team)) if b.key == "needs_vol_all").click().run()
    shown = " ".join(_texts(_tab(team)))
    assert "Ski front of house \u00b7 " in shown and "Equestrian \u00b7 " in _labels(_tab(team))
    assert not hasattr(needs_view, "_ski_spots_note")


# ---------------------------------------------------------------------------
# (e) No volunteer named, for any role
# ---------------------------------------------------------------------------
def test_no_volunteer_is_named_on_the_tab_for_any_role(monkeypatch, sample_snapshot):
    staff = sample_snapshot.staff
    vols = [n for n in staff.loc[staff["role"] == "volunteer", "name"] if n]
    assert vols
    for role in (VT, PM, LEAD, STAFF):
        at = run_page(monkeypatch, "needs", role, {"tab": "volunteers"})
        assert errors(at) == [], role
        alls = [b for b in _buttons(_tab(at)) if b.key == "needs_vol_all"]
        if alls:
            alls[0].click().run()
        tab = _tab(at)
        names = at.session_state["_rb_btn_names"] if "_rb_btn_names" in at.session_state else {}
        shown = " ".join(_texts(tab) + [str(b.label) for b in _buttons(tab)] + [str(v) for v in names.values()])
        assert not [n for n in vols if n in shown or people.short_name(n) in shown], role


# ---------------------------------------------------------------------------
# (f) A program manager asks the volunteer team on My programs' spots, and nothing on others
# ---------------------------------------------------------------------------
def test_a_program_manager_asks_on_my_programs_spots_and_nothing_on_others(monkeypatch):
    own = run_page(monkeypatch, "needs", PM, {"tab": "volunteers", "programs": C.DEPARTMENT_CALENDARS[EQ]})
    assert errors(own) == []
    if [b for b in _buttons(_tab(own)) if b.key == "needs_vol_all"]:
        next(b for b in _buttons(_tab(own)) if b.key == "needs_vol_all").click().run()
    asks = [b for b in _buttons(_tab(own)) if str(b.key or "").startswith("needs-vol-ask-")]
    assert asks and {b.label for b in asks} == {needs_view.ASK_THE_TEAM}
    other = run_page(monkeypatch, "needs", PM, {"tab": "volunteers"})  # Recreation's program manager
    other.selectbox(key="needs_vol_dept").set_value("All programs").run()
    assert errors(other) == []
    if [b for b in _buttons(_tab(other)) if b.key == "needs_vol_all"]:
        next(b for b in _buttons(_tab(other)) if b.key == "needs_vol_all").click().run()
    assert "Equestrian \u00b7 " in _labels(_tab(other))  # the spots are listed
    assert not [b for b in _buttons(_tab(other)) if str(b.key or "").startswith(("needs-vol-ask-", "needs-vol-offer-"))]
    assert not [s for s in other.selectbox if s.key == "needs_vol_pick"]


# ---------------------------------------------------------------------------
# (g) The offer pop-up's done lines
# ---------------------------------------------------------------------------
def _dialog(at):
    def walk(node):
        if getattr(node, "type", "") == "dialog":
            return node
        return next((hit for child in getattr(node, "children", {}).values() if (hit := walk(child)) is not None),
                    None)
    found = walk(at._tree)
    assert found is not None, "no pop-up is open"
    return found


def test_after_offering_the_pop_up_says_offered_to_n_volunteers_free_then_with_withdraw(monkeypatch, sample_snapshot):
    from .test_signoff import _volunteer_spot
    e, _ = _volunteer_spot(sample_snapshot)
    if e is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    at = run_page(monkeypatch, "needs", VT, {"offer": str(e["event_id"])})
    assert errors(at) == []
    go = next(b for b in _buttons(_dialog(at)) if str(b.key or "").endswith("-go"))
    n = int(re.search(r"Offer it to (\d+) volunteers?", go.label).group(1))
    go.click().run()
    assert errors(at) == []
    box = _dialog(at)
    shown = " ".join(_texts(box))
    assert f"Offered to {ui.plural(n, 'volunteer')} free then" in shown
    assert "It's at the top of their Home now" not in shown  # said once, as the one line
    assert [b.label for b in _buttons(box) if b.label.startswith("Withdraw")] == ["Withdraw"]
    assert offer_view.offered_line(1) == "Offered to 1 volunteer free then"
    # Closed, the row in the list says where it stands, counted, and offers it no second time.
    at.session_state["needs_cover"] = None
    at.run()
    alls = [b for b in _buttons(_tab(at)) if b.key == "needs_vol_all"]
    if alls:
        alls[0].click().run()
    assert errors(at) == []
    assert f"Offered to {ui.plural(n, 'volunteer')} \u00b7 no answer yet" in " ".join(_texts(_tab(at)))


def test_after_asking_the_pop_up_says_asked_the_volunteer_team_with_withdraw(monkeypatch, sample_snapshot):
    from .test_signoff import _volunteer_spot
    e, _ = _volunteer_spot(sample_snapshot)
    if e is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    at = run_page(monkeypatch, "needs", PM, {"offer": str(e["event_id"]),
                                             "programs": C.DEPARTMENT_CALENDARS[e["department"]]})
    assert errors(at) == []
    ask = next(b for b in _buttons(_dialog(at)) if str(b.key or "").endswith("-ask"))
    ask.click().run()
    assert errors(at) == []
    box = _dialog(at)
    shown = " ".join(_texts(box))
    assert offer_view.ASKED_LINE in shown and "waiting for the volunteer team" not in shown
    assert [b.label for b in _buttons(box) if b.label.startswith("Withdraw")] == ["Withdraw"]
    # The next run reads where the ask stands, as before.
    at.run()
    shown = " ".join(_texts(_dialog(at)))
    assert "Asked \u00b7 waiting for the volunteer team" in shown


# ---------------------------------------------------------------------------
# (h) A ski shift is changed on the ski sheet; (i) no "Offer a spot" select box
# ---------------------------------------------------------------------------
def test_a_ski_shift_row_says_change_it_on_the_ski_sheet_and_has_no_offer(monkeypatch):
    at = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    next(b for b in _buttons(_tab(at)) if b.key == "needs_vol_all").click().run()
    assert errors(at) == []
    shown = " ".join(_texts(_tab(at)))
    assert "Ski front of house" in shown and "Change it on the ski sheet" in shown
    names = at.session_state["_rb_btn_names"] if "_rb_btn_names" in at.session_state else {}
    offers_ = [k for k in names if k.startswith(("needs-vol-offer-", "needs-vol-up-"))]
    assert not [k for k in offers_ if " Ski " in f" {names[k]}"]


def test_no_offer_a_spot_select_box(monkeypatch):
    for role, query in ((VT, {}), (PM, {"programs": C.DEPARTMENT_CALENDARS[EQ]}), (LEAD, {})):
        at = run_page(monkeypatch, "needs", role, {"tab": "volunteers", **query})
        assert errors(at) == [], role
        assert not [s for s in at.selectbox if s.key == "needs_vol_pick" or "Offer a spot" in str(s.label)
                    or "offer a spot" in str(s.label)], role


# ---------------------------------------------------------------------------
# Where each spot stands, in words
# ---------------------------------------------------------------------------
def test_where_a_spot_stands_in_words_counted_never_named():
    offered = {"asked": ["v1", "v2", "v3"], "taken": [], "passed": []}
    assert signoffs.stands_words(seats.OFFERED, offered) == "Offered to 3 volunteers \u00b7 no answer yet"
    assert signoffs.stands_words(seats.OFFERED, {**offered, "taken": ["v1"], "passed": ["v2"]}) == \
        "Offered to 3 volunteers \u00b7 taken by a volunteer \u00b7 1 said no thanks"
    assert signoffs.stands_words(seats.FILLED, {**offered, "taken": ["v1"]}) == "Taken by a volunteer"
    assert signoffs.stands_words(seats.FILLED, {**offered, "taken": ["v1", "v2"]}) == "Taken by 2 volunteers"
    assert signoffs.stands_words(seats.FILLED, None) == "Filled"
    assert signoffs.stands_words(seats.ASKED, None, asked="Asked by the Equestrian program manager") == \
        "Asked by the Equestrian program manager"
    assert signoffs.stands_words(seats.ASKED, None, asked="Asked by Leadership", hands=2) == \
        "Asked by Leadership \u00b7 2 volunteers said they can help"
    assert signoffs.stands_words(seats.OPEN, None, hands=2) == "2 volunteers said they can help"
    assert signoffs.stands_words(seats.OPEN, None, hands=1) == "A volunteer said they can help"
    assert signoffs.stands_words(seats.OPEN, None) == ""


def test_the_urgent_rows_show_seats_and_who_asked(monkeypatch):
    at = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    assert errors(at) == []
    first = next(m.value for m in _walk(_tab(at)) if type(m).__name__ == "Markdown" and "rb-st-needs" in str(m.value)
                 and "Urgent" in str(m.value))
    assert "rb-seats" in first and "volunteer spot" in first  # '0 of 1 volunteer spot filled' for a screen reader
    assert "Roundup: short within 3 days" in html.unescape(re.sub(r"<[^>]+>", " ", first)) or "Asked by" in first
    assert "free then" not in re.sub(r"<[^>]+>", " ", first)  # said once, on Approve


def test_nothing_short_says_every_spot_is_filled(monkeypatch):
    monkeypatch.setattr(needs, "volunteer_spots", lambda *a, **k: pd.DataFrame(columns=needs.SPOT_COLUMNS))
    at = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    assert errors(at) == []
    assert needs_view.ALL_FILLED in " ".join(_texts(_tab(at)))


# Kept for older callers.
def test_the_old_names_are_kept():
    for name in ("render", "_volunteer_body", "_volunteer_dialog", "_ask_team_dialog", "helpers_up"):
        assert callable(getattr(needs_view, name)), name
    for name in ("panel", "rows", "free_ids", "free_words"):
        assert callable(getattr(signoff, name)), name
    for name in ("rows", "state", "words", "to_sign_off"):
        assert callable(getattr(signoffs, name)), name
    assert signoffs.STATES and offers and planning and rules and store


# ---------------------------------------------------------------------------
# To do's "within 3 days" is on the tab too; a booking's name that wraps lines up on the left
# ---------------------------------------------------------------------------
def test_the_count_line_says_to_dos_within_3_days_with_the_same_number(monkeypatch, sample_snapshot):
    from roundup.todo import now_for
    at = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    assert errors(at) == []
    line = next(str(m.value) for m in _walk(_tab(at)) if type(m).__name__ == "Markdown"
                and "rb-vt-count" in str(m.value))
    found = re.search(r"<b>(\d+)</b> spots? within (\d+) days?", line)
    assert found, line
    soon = needs.soon_days()
    assert int(found.group(2)) == soon
    want = needs.spots_soon(sample_snapshot.events, sample_snapshot.ski_volunteers,
                            TODAY, now=now_for("sample", TODAY))
    rows_ = needs_view.spot_rows(SimpleNamespace(
        snap=sample_snapshot, fold_ski=lambda df: df, plans=SimpleNamespace(shift_offers=None, offer_asks=None),
        roster=None, by_id={str(e["event_id"]): e for e in sample_snapshot.events.to_dict("records")},
        default_day=TODAY), TODAY, TODAY + pd.Timedelta(days=13), None, NOW)
    assert needs_view.soon_spots(rows_, TODAY, soon) == int(want["spots"].sum())
    assert "\u00a0\u00b7 <b>" in line  # no line starts with "·"


def test_a_wrapped_booking_name_lines_up_on_the_left():
    assert '[class*="st-key-vt-see-"] button div' in needs_view.VOL_CSS
    assert "text-align:left" in needs_view.VOL_CSS.split('[class*="st-key-vt-see-"] button div', 1)[1].split("}")[0]
