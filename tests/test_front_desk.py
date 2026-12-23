"""Front desk on a Ski & Snowboard staff member's Home (views/front_desk.py; owner, Dec 23, 2026): a "My day | Front
desk" switch at the top of Home, Front desk drawing the whole day's ski board (programs.ski_day_board, the ski Day
tab's own board), remembered in this browser's own cookie rb_desk ("1" or "0", never a name or a staff id), with
sign-in on too; ?desk=1 or ?desk=0 in the address wins.

Invented data only: the sample is searched for the people a test needs, and nobody is named here."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from roundup import data, prefs, ui
from roundup import config as C
from roundup.views import front_desk

from .test_pages import errors, h1s, helps, open_as, run_page
from .test_polish_home import _block

STAFF = "Staff member"
TODAY = date(2026, 12, 16)  # a Wednesday in the sample's weeks, with ski lessons
MORNING = datetime(2026, 12, 16, 7, 0)
SKI = front_desk.DEPARTMENT


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: MORNING)


def _one(snap, dept: str, volunteer: bool = False) -> str:
    staff = snap.staff[snap.staff["department"] == dept].sort_values("staff_id")
    staff = staff[(staff["role"] == "volunteer") == volunteer]
    assert not staff.empty, (dept, volunteer)
    return str(staff.iloc[0]["staff_id"])


def _ctx(snap, role: str, staff_id: str = "") -> SimpleNamespace:
    return SimpleNamespace(view=ui.View(role=role, staff_id=staff_id), snap=snap)


# ---------------------------------------------------------------------------
# The cookie (prefs.py, pure)
# ---------------------------------------------------------------------------
def test_the_desk_cookie_holds_one_or_zero_and_nothing_else():
    assert prefs.desk_parse("1") is True and prefs.desk_parse("0") is False
    for raw in ("", None, "yes", "2", "pat-ember", "1; rb_view=as-leadership"):
        assert prefs.desk_parse(raw) is None
    on, off = prefs.desk_cookie_js(True), prefs.desk_cookie_js(False)
    assert on.startswith("document.cookie = 'rb_desk=1; max-age=") and "path=/; SameSite=Lax" in on
    assert off.startswith("document.cookie = 'rb_desk=0; max-age=")
    # Whatever it is handed, only "1" or "0" can get in: never a name or a staff id.
    assert prefs.desk_cookie_js("pat-ember") == on and prefs.desk_cookie_js("") == off
    assert prefs.desk_cookie_script(True) == f"<script>{on}</script>"
    assert prefs.DESK_COOKIE != prefs.COOKIE  # its own cookie: rb_view is written whole on a role change


# ---------------------------------------------------------------------------
# Who gets the switch
# ---------------------------------------------------------------------------
def test_only_a_ski_staff_member_who_isnt_a_volunteer_is_offered_it(sample_snapshot):
    snap = sample_snapshot
    ski, rec = _one(snap, SKI), _one(snap, "Recreation")
    assert front_desk.offered(_ctx(snap, STAFF, ski))
    assert not front_desk.offered(_ctx(snap, STAFF, rec))
    assert not front_desk.offered(_ctx(snap, "Volunteer", _one(snap, SKI, volunteer=True)))
    assert not front_desk.offered(_ctx(snap, STAFF, _one(snap, SKI, volunteer=True)))
    for role in ("Program manager", "Leadership", "Volunteer team"):
        assert not front_desk.offered(_ctx(snap, role, ski)), role
    assert not front_desk.offered(_ctx(snap, STAFF, ""))          # Roundup couldn't match them
    assert not front_desk.offered(_ctx(snap, STAFF, "not-on-the-list"))


def test_front_desk_goes_to_exactly_the_staff_members_who_may_check_people_in(sample_snapshot):
    """One rule for "ski staff" (checkin.own_department): every sample staff member, viewed as a Staff member, gets
    the switch exactly when the ski board lets them check people in (checkin_view.allowed)."""
    from roundup.views import checkin_view
    snap = sample_snapshot
    offered = 0
    for sid in snap.staff["staff_id"].astype(str):
        ctx = SimpleNamespace(view=ui.View(role=STAFF, staff_id=sid), snap=snap, store=object())
        assert front_desk.offered(ctx) == checkin_view.allowed(ctx), sid
        offered += front_desk.offered(ctx)
    assert offered  # the sample has ski staff who get it


# ---------------------------------------------------------------------------
# Which view Home opens on (pure: a stand-in for Streamlit's session and address)
# ---------------------------------------------------------------------------
@pytest.fixture
def fake_st(monkeypatch):
    fake = SimpleNamespace(session_state={}, query_params={})
    monkeypatch.setattr(front_desk, "st", fake)
    cookie = {"value": ""}
    monkeypatch.setattr(ui, "_cookie", lambda name: cookie["value"] if name == prefs.DESK_COOKIE else "")
    fake.cookie = cookie
    return fake


def test_a_new_address_beats_the_session_which_beats_the_cookie(fake_st):
    ctx = None
    assert front_desk.chosen(ctx) == front_desk.MY_DAY                 # nothing remembered: My day
    fake_st.cookie["value"] = "1"
    assert front_desk.chosen(ctx) == front_desk.FRONT_DESK             # the cookie
    fake_st.session_state[front_desk.SAVED] = False
    assert front_desk.chosen(ctx) == front_desk.MY_DAY                 # this session's pick beats the cookie
    fake_st.query_params["desk"] = "1"
    assert front_desk.chosen(ctx) == front_desk.FRONT_DESK             # a new address beats them both
    assert fake_st.session_state[front_desk.SAVED] is True             # and is what's kept next
    assert fake_st.session_state.pop(front_desk.WRITE) is True         # the pick had saved "0" there
    # Only a new address counts: a pick since stands while the same address stays.
    fake_st.session_state[front_desk.SAVED] = False
    assert front_desk.chosen(ctx) == front_desk.MY_DAY
    fake_st.query_params["desk"] = "0"
    fake_st.cookie["value"] = "1"
    fake_st.session_state.pop(front_desk.SAVED)
    assert front_desk.chosen(ctx) == front_desk.MY_DAY
    assert fake_st.session_state[front_desk.WRITE] is False            # the browser keeps what the address said
    fake_st.query_params["desk"] = "nonsense"
    assert front_desk.chosen(ctx) == front_desk.MY_DAY


def test_a_pick_is_kept_in_the_session_saved_once_and_put_in_the_address(fake_st):
    fake_st.session_state[front_desk.KEY] = front_desk.FRONT_DESK
    front_desk._picked()
    assert fake_st.session_state[front_desk.SAVED] is True and fake_st.session_state[front_desk.WRITE] is True
    assert fake_st.query_params["desk"] == "1" and fake_st.session_state[front_desk.ADDRESS] == "1"
    # The cookie read when the session started still says nothing, yet the session's pick stands.
    assert front_desk.chosen(None) == front_desk.FRONT_DESK
    fake_st.session_state.pop(front_desk.WRITE)
    fake_st.session_state[front_desk.KEY] = front_desk.MY_DAY
    front_desk._picked()
    assert fake_st.query_params["desk"] == "0" and front_desk.chosen(None) == front_desk.MY_DAY


# ---------------------------------------------------------------------------
# Home, as a ski staff member
# ---------------------------------------------------------------------------
def _saved(at) -> list[str]:
    return [str(h.value) for h in at.html if f"{prefs.DESK_COOKIE}=" in str(h.value)]


def _board_shown(at) -> bool:
    return any(e.label == "How to read this board" for e in at.expander)


def _switch(at):
    found = [s for s in at.segmented_control if s.key == front_desk.KEY]
    return found[0] if found else None


@pytest.fixture
def no_cookie(monkeypatch):
    monkeypatch.setattr(ui, "_cookie", lambda name: "")


def test_a_ski_staff_member_switches_home_to_front_desk(monkeypatch, sample_snapshot, no_cookie):
    sid = _one(sample_snapshot, SKI)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    switch = _switch(at)
    assert switch is not None and switch.value == front_desk.MY_DAY
    assert switch.options == [front_desk.MY_DAY, front_desk.FRONT_DESK]
    assert _block(at, front_desk.ROW) is not None
    assert h1s(at)[0].startswith("My day") and not _board_shown(at)   # the usual My day
    assert _saved(at) == []
    my_day_title = h1s(at)[0].split(": ", 1)[1]
    switch.set_value(front_desk.FRONT_DESK).run()
    assert errors(at) == []
    assert _board_shown(at)                                            # the ski Day tab's own board
    heads = [h.replace(ui.NBSP, " ") for h in h1s(at)]
    assert len(heads) == 1 and heads[0].startswith("Front desk: Today · ") and helps(at) == 1
    # The toolbar reads as My day's, so it wraps the same way and the switch under it never moves on a click.
    assert h1s(at)[0].split(": ", 1)[1] == my_day_title
    assert at.query_params["desk"] in ("1", ["1"])
    [script] = _saved(at)
    assert "rb_desk=1;" in script
    at.run()
    assert errors(at) == [] and _saved(at) == [] and _board_shown(at)   # saved once, not on every run
    # Another page, then Home again in the same session: still Front desk (the cookie read at the start said nothing).
    from .test_pages import again
    again(monkeypatch, at, "my")
    assert errors(at) == []
    at.query_params.pop("desk", None)
    again(monkeypatch, at, "home")
    assert errors(at) == [] and _board_shown(at) and _switch(at).value == front_desk.FRONT_DESK
    # And back to My day.
    _switch(at).set_value(front_desk.MY_DAY).run()
    assert errors(at) == [] and not _board_shown(at) and h1s(at)[0].startswith("My day")
    assert "rb_desk=0;" in _saved(at)[0]


def test_the_address_opens_front_desk_and_a_recreation_instructor_gets_no_switch(monkeypatch, sample_snapshot,
                                                                                no_cookie):
    sid = _one(sample_snapshot, SKI)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat(), "desk": "1"}, view_person=sid)
    assert errors(at) == [] and _board_shown(at) and _switch(at).value == front_desk.FRONT_DESK
    assert len(h1s(at)) == 1 and helps(at) == 1
    rec = _one(sample_snapshot, "Recreation")
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat(), "desk": "1"}, view_person=rec)
    assert errors(at) == [] and _switch(at) is None and not _board_shown(at)
    assert h1s(at)[0].startswith("My day")


def test_the_cookie_opens_front_desk_with_sign_in_on(monkeypatch, sample_snapshot):
    from roundup import auth

    from .test_pages import _principal
    staff = sample_snapshot.staff
    row = staff[(staff["department"] == SKI) & (staff["role"] != "volunteer") & (staff["email"].astype(str) != "")]
    assert not row.empty
    email = str(row.sort_values("staff_id").iloc[0]["email"])
    monkeypatch.setenv("ROUNDUP_AUTH", "azure")
    monkeypatch.setattr(auth, "request_headers", lambda: _principal(["Roundup.Staff"], email=email, name="Sam Example"))
    monkeypatch.setattr(ui, "_cookie", lambda name: "1" if name == prefs.DESK_COOKIE else "")
    at = run_page(monkeypatch, "home", query={"day": TODAY.isoformat()})
    assert errors(at) == []
    assert _board_shown(at) and _switch(at).value == front_desk.FRONT_DESK
    assert _saved(at) == []  # the cookie already says so

