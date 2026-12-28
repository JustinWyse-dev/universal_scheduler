"""Every page opens without an error, for every "View as" role, in sample mode only.

The app runs headless through Streamlit's AppTest. data/raw/ is pointed at an empty folder first, so
these tests can never read real data even on a computer that has a snapshot.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import ui

RUNNER = str(Path(__file__).resolve().parent / "apps" / "page_runner.py")
# url_path -> the words its one h1 starts with
PAGES = {"home": "Home", "calendar": "Calendar", "programs": "Program schedules", "needs": "Open needs",
         "my": "My schedule", "my-availability": "My availability", "team": "Team availability",
         "assign": "Assignments", "prepare": "Prepare files", "availability": "Booking",
         "sales": "Sales", "conflicts": "Conflicts", "staff": "Staff & hours", "resources": "Vehicles & rooms",
         "health": "About the data", "ski-instructor": "Ski lessons"}


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def run_page(monkeypatch, page: str, role: str | None = None, query: dict | None = None) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=120)
    if role:
        at.session_state["view_role"] = role
    for k, v in (query or {}).items():
        at.query_params[k] = v
    if "day" in (query or {}):
        at.session_state[ui.RUNS_KEY] = 1  # a link inside a session: a day gone by opens (tests/test_today.py)
    at.run()
    return at


def errors(at: AppTest) -> list[str]:
    """What broke: every exception the page shows, and "This page couldn't load" (app.py runs each page through
    help.run_page, which shows that in place of a page that raised; with sign-in on, a deployed copy, it hides
    the details, so only that message says the page broke)."""
    from roundup import help as page_help
    found = [str(e.value)[:300] for e in at.exception]
    return found + [page_help.BROKE for m in at.markdown if page_help.BROKE in m.value]


def h1s(at: AppTest) -> list[str]:
    """The page's top-level headings, from st.title or ui.show_title's <h1>."""
    import re
    found = [t.value for t in at.title]
    for m in at.markdown:
        found += [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<h1[^>]*>(.*?)</h1>", m.value, flags=re.S)]
    return found


def helps(at: AppTest) -> int:
    """How many Help pop-overs the page shows (help.button)."""
    def count(node) -> int:
        n, proto = 0, getattr(node, "proto", None)
        if proto is not None and hasattr(proto, "WhichOneof"):
            try:
                n = int(proto.WhichOneof("type") == "popover" and proto.popover.label == "Help")
            except (TypeError, ValueError):
                pass
        return n + sum(count(child) for child in getattr(node, "children", {}).values())
    return count(at.main)


@pytest.mark.parametrize("page", PAGES)
def test_every_page_opens(monkeypatch, page):
    """Each page opens with its one h1 and one Help beside it (help.title, or help.title_beside in a toolbar)."""
    at = run_page(monkeypatch, page)
    assert errors(at) == []
    heads = h1s(at)
    assert len(heads) == 1 and heads[0].startswith(PAGES[page]), heads
    assert helps(at) == 1


@pytest.mark.parametrize("role", C.VIEW_ROLES)
@pytest.mark.parametrize("page", ["home", "programs", "needs", "conflicts", "my", "my-availability", "team",
                                  "assign", "prepare"])
def test_every_role_opens_its_main_pages(monkeypatch, page, role):
    """Every role, every main page: no error, one h1 and one Help (the display role gets only the TV board,
    which has neither). A page the role never needs (ui.MENU_HIDE) stays closed: its name, who it is for and
    the way Home, with no Help about a page the person can't use (app.page_closed)."""
    at = run_page(monkeypatch, page, role)
    assert errors(at) == []
    board = role == C.DISPLAY_ROLE
    closed = page in ui.MENU_HIDE.get(role, set())
    assert (len(h1s(at)), helps(at)) == ((0, 0) if board else (1, 0) if closed else (1, 1)), (page, role)
    if closed:
        assert any("This page is for" in m.value for m in at.markdown), (page, role)


def test_a_toolbar_title_keeps_what_belongs_together_on_one_line(monkeypatch):
    """The day or week beside Help wraps only between whole parts (help.title_words): Open needs never starts a
    line with "·", and Program schedules keeps a week's days ("14–20") and its year together."""
    import html
    at = run_page(monkeypatch, "needs", "Program manager", {"day": "2026-12-15"})
    assert errors(at) == []
    # Open needs opens on its Next 14 days (needs.RANGES): the range's two days, each kept whole.
    assert "Open needs\u00a0· Tue\u00a0Dec\u00a015 to Mon\u00a0Dec\u00a028" in html.unescape(h1s(at)[0])
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "lodge", "day": "2026-12-15"})
    assert errors(at) == []
    assert "Week of December 14\u2060–\u206020,\u00a02026" in html.unescape(h1s(at)[0])


@pytest.mark.parametrize("cal", sorted(C.CALENDARS))
def test_every_program_has_one_title_with_help_beside_it(monkeypatch, cal):
    """Each program's board (the ski section, the school district's term, a week of cards...): one h1 that
    names the program, and one Help."""
    import html
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": cal})
    assert errors(at) == []
    heads = [html.unescape(h) for h in h1s(at)]
    assert len(heads) == 1 and heads[0].startswith(f"Program schedules · {C.CALENDARS[cal]['label']}"), heads
    assert helps(at) == 1


def _html(at: AppTest) -> str:
    return "".join(str(getattr(e, "proto", "")) for e in at.get("html"))


def _utah_at(monkeypatch, when: str):
    """Utah's clock, set: the board always shows now."""
    from datetime import datetime

    from roundup import data
    now = datetime.fromisoformat(when)
    monkeypatch.setattr(data, "mountain_now", lambda: now)
    return now


def _board(at: AppTest) -> str:
    """The board's own html (the block holding #rb-tv), as the browser gets it."""
    return "".join(e.proto.body for e in at.get("html") if 'id="rb-tv"' in getattr(getattr(e, "proto", None), "body", ""))


def test_tv_board_opens_on_its_own_address(monkeypatch):
    _utah_at(monkeypatch, "2026-12-12 08:00")  # a Saturday in the sample's weeks
    at = run_page(monkeypatch, "home", query={"board": "ski-tv"})
    assert errors(at) == []
    page = _html(at)
    assert 'id=\\"rb-tv\\"' in page
    assert "Saturday, December 12" in page and "Sample data" in page
    assert not at.sidebar.selectbox  # no "View as" on the TV: nothing to click
    assert h1s(at) == []  # the board's own heading is inside it, not the app's page title


@pytest.mark.parametrize("page", ["home", "programs"])
def test_display_role_sees_only_the_board(monkeypatch, page):
    _utah_at(monkeypatch, "2026-12-12 08:00")
    at = run_page(monkeypatch, page, C.DISPLAY_ROLE)
    assert errors(at) == []
    page_html = _html(at)
    # The whole schedule, live (the sample's own "as of" isn't shown).
    assert "Live · refreshed" in page_html and "Every program" in page_html and "Schedule as of" not in page_html
    assert h1s(at) == []  # no page of the app, only the board


def test_display_role_ignores_the_day_in_the_address(monkeypatch):
    """The app's pages share a day in the address (?day=); the board always shows now, on Utah's clock."""
    _utah_at(monkeypatch, "2026-12-12 08:00")
    at = run_page(monkeypatch, "home", C.DISPLAY_ROLE, {"day": "2026-12-14"})
    assert errors(at) == []
    board = _board(at)
    assert "Saturday, December 12" in board and "Monday, December 14" not in board
    assert "demo" not in board.lower()


def test_after_the_last_lesson_the_board_shows_the_next_day(monkeypatch):
    """In the evening the wall shows the next day with lessons, labelled (worked out from the sample here,
    never written into the test)."""
    from datetime import timedelta

    from roundup import data, tv
    now = _utah_at(monkeypatch, "2026-12-12 19:30")
    at = run_page(monkeypatch, "home", C.DISPLAY_ROLE)
    assert errors(at) == []
    snap = data.load_snapshot("sample")
    nxt = tv.board_for(snap.events, snap.staff, now, horses=tv.horse_names(snap.resources))
    assert nxt.ahead and nxt.rows and nxt.day > now.date()
    label = "Tomorrow" if nxt.day == now.date() + timedelta(days=1) else "Next"
    assert f"{label} · {nxt.day:%A, %B} {nxt.day.day}" in _board(at)
    assert label == "Tomorrow"  # the sample's Sunday has lessons


def test_every_program_board_follows_the_address(monkeypatch):
    _utah_at(monkeypatch, "2026-12-12 08:00")
    at = run_page(monkeypatch, "home", query={"board": "tv", "programs": "equestrian", "day": "2026-12-14"})
    assert errors(at) == []
    page_html = _html(at)
    assert 'id=\\"rb-tv\\"' in page_html and "Equestrian" in page_html
    assert "Saturday, December 12" in _board(at)  # today, whatever day the address names
    assert not at.sidebar.selectbox  # nothing to click on the wall


def test_the_assignments_note_says_the_demo_is_shared(monkeypatch):
    """Assignments and Conflicts say that everyone sees a change to the shared sample data and how long it
    lasts, in words without "demo" (Roundup is a real tool); the reset button isn't named, since only someone
    with the reset code sees it."""
    from types import SimpleNamespace

    from roundup.views import assign, conflicts
    ctx = SimpleNamespace(snap=SimpleNamespace(mode="sample"))
    lasts = "Changes last until the sample data starts over (each night and whenever Roundup is updated)."
    said = [assign.mode_note(ctx), conflicts._shared(ctx)]
    assert "everyone using it sees your changes" in said[0] and "Everyone using the sample data sees it" in said[1]
    assert all(lasts in s and "demo" not in s.lower() for s in said)
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    assert "nobody else sees them" in assign.mode_note(ctx) and conflicts._shared(ctx) == ""


def test_the_demo_is_shared_so_a_published_plan_reaches_the_board(monkeypatch):
    """Two testers on one server share the demo: what one saves is in the other's store."""
    from roundup import store
    first = store.shared_demo_store(day="2026-12-16")
    second = store.shared_demo_store(day="2026-12-16")
    assert first is second
    assert store.shared_demo_store(day="2026-12-17") is not first  # a new day starts over
    fresh = store.reset_demo_store(day="2026-12-17")
    assert fresh is store.shared_demo_store(day="2026-12-17")


def _texts(at: AppTest) -> str:
    return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [b.label for b in at.button]
                    + [i.value for i in at.info])


def test_assignments_lets_a_program_manager_plan_and_others_only_look(monkeypatch):
    # Program managers plan here, and Leadership as they do, in every program (the owner, Dec 21, 2026).
    for role in ("Program manager", "Leadership"):
        at = run_page(monkeypatch, "assign", role, {"tab": "drafts"})  # Home's "N drafts to publish" link
        assert errors(at) == []
        labels = [b.label for b in at.button]
        # Each of the seed's drafts can be published ("Publish", or "Publish anyway" on one that breaks a rule;
        # "Publish the N that are clear" is for My programs only, from today on: tests/test_approvals_count.py).
        assert any(x.startswith("Publish") for x in labels), role
        assert "draft" in _texts(at) and "can see published plans here but not change them" not in _texts(at), role
        # Availability waiting for approval is on Team availability, linked from here.
        assert any("waiting for approval" in str(pl.proto) for pl in at.get("page_link")), role
    at = run_page(monkeypatch, "assign", "Lodge & operations")
    assert errors(at) == []
    assert "can see published plans here but not change them" in _texts(at)
    labels = [b.label for b in at.button]
    assert "Approve" not in labels and not any(x.startswith("Publish") for x in labels)


def test_my_schedule_shows_a_staff_member_their_own_and_asks_no_reason(monkeypatch):
    at = run_page(monkeypatch, "my", "Staff member")
    assert errors(at) == []
    assert h1s(at) == ["My schedule: My schedule"] or h1s(at)[0].startswith("My schedule")
    text = _texts(at)
    assert "Ask for time off" in " ".join(e.label for e in at.expander)
    assert "No reason is asked for" in text
    assert any(b.label.startswith("Add these to my calendar") for b in at.get("download_button")) or \
        "Nothing on the shared calendars" in text


def test_the_address_can_pick_the_view_as_role(monkeypatch):
    at = run_page(monkeypatch, "assign", query={"as": "manager", "tab": "drafts"})
    assert errors(at) == []
    assert at.session_state["view_role"] == "Program manager"
    assert any(b.label.startswith("Publish") for b in at.button)  # only a role that publishes sees drafts
    at = run_page(monkeypatch, "home", query={"as": "not-a-role"})
    assert errors(at) == [] and at.session_state["view_role"] == "Leadership"


def test_a_staff_member_asks_for_time_off_and_a_manager_approves_it(monkeypatch):
    at = run_page(monkeypatch, "my", "Staff member")
    who = at.session_state["view_person"]
    db = at.session_state["_rb_store_sample"]
    had = set(db.rows("availability_exceptions", staff_id=who)["id"])  # "View as" opens on someone with bookings
    [ask] = [b for b in at.button if b.label == "Ask for time off"]
    ask.click().run()
    assert errors(at) == []
    mine = db.rows("availability_exceptions", staff_id=who)
    mine = mine[~mine["id"].isin(had)]
    assert list(mine["status"]) == ["proposed"] and mine.iloc[0]["kind"] == "off"
    assert db.rows("audit_log").iloc[-1]["role"] == "Staff member"
    # The manager sees it waiting on Team availability ("To approve") and approves it.
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "team")
    at.session_state["view_role"] = "Program manager"
    at.session_state["view_depts"] = []  # every program: Approve shows only for people in My programs
    at.run()
    at.selectbox(key="team_dept").set_value("Every program").run()
    assert errors(at) == []
    approve = [b for b in at.button if b.label == "Approve"]
    assert approve
    rid = int(mine.iloc[0]["id"])
    approve[-1].click().run()  # waiting items are listed oldest first: theirs is the last
    assert errors(at) == []
    assert db.get("availability_exceptions", rid)["status"] == "approved"
    assert db.rows("audit_log").iloc[-1]["action"] == "approved"


def test_a_program_manager_makes_a_file(monkeypatch):
    """Making a file from the sample. A file refused for old data is covered in tests/test_exports.py
    (test_old_or_unknown_sources_stop_a_file): Prepare files has no pretend clock to show it."""
    at = run_page(monkeypatch, "prepare", "Program manager")
    assert errors(at) == []
    make = at.button(key="cr-make")
    assert not make.disabled
    make.click().run()
    assert errors(at) == []
    made = at.session_state["_rb_store_sample"].rows("export_batches")
    assert list(made["kind"]) == ["change_requests"] and made.iloc[0]["built_by_role"] == "Program manager"
    assert len(made.iloc[0]["sha256"]) == 64 and made.iloc[0]["expires_at"] > made.iloc[0]["built_at"]
    assert any(b.label.startswith("Download RU-") or b.label.startswith("Download ")
               for b in at.get("download_button"))
    assert "never email" in _texts(at).lower() or "Never email" in _texts(at)


def test_only_the_right_roles_can_make_files(monkeypatch):
    at = run_page(monkeypatch, "prepare", "Leadership")
    assert errors(at) == []
    keys = {b.key for b in at.button}
    assert not {"cr-make", "hoc-make"} & keys and "you can look" in _texts(at)
    at = run_page(monkeypatch, "prepare", "Volunteer team")
    assert errors(at) == []
    keys = {b.key for b in at.button}
    assert "hoc-make" in keys and "cr-make" not in keys


def _pin_sample_week(monkeypatch) -> None:
    """Conflicts starts at today: pin today (8:00 AM) to the sample's own first week, so the hits these tests
    approve are still ahead whatever the real date is."""
    from datetime import datetime, time

    from roundup import data
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8)))
    monkeypatch.setattr(data, "mountain_today", lambda: C.SAMPLE_ANCHOR_DATE)


def _open_conflict(at: AppTest) -> str:
    """The key (ui.wkey) of the conflict open beside Conflicts' list."""
    [h] = [x for m in at.markdown for x in re.findall(r"class='rb-cp-meta' data-hit='([0-9a-f]+)'", m.value)]
    return h


def test_a_program_manager_approves_and_withdraws_an_exception(monkeypatch):
    _pin_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", "Program manager")
    assert errors(at) == []
    # Fine as booked, Planned this way: the approver's yes is an exception, kept with its reason.
    h = next(b.key[len("fab-save-cp"):] for b in at.button if b.key and b.key.startswith("fab-save-cp"))
    at.radio(key=f"fab-why-cp{h}").set_value("Planned this way")
    at.button(key=f"fab-save-cp{h}").click().run()
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    made = db.rows("overrides")
    assert len(made) == 1 and made.iloc[0]["status"] == "active" and made.iloc[0]["reason"] == "Planned this way"
    assert made.iloc[0]["approved_by_role"] == "Program manager"
    assert db.rows("audit_log").iloc[-1]["table_name"] == "overrides"
    # Still listed, under Fine as booked, with a way to take it back.
    at.pills(key="conf_kinds").set_value("fine").run()
    assert errors(at) == []
    at.button(key=f"cr-{h}").click().run()
    withdraw = [b for b in at.button if b.label == "Withdraw"]
    assert len(withdraw) == 1
    withdraw[0].click().run()
    assert errors(at) == []
    assert db.get("overrides", int(made.iloc[0]["id"]))["status"] == "withdrawn"


def test_only_the_named_approver_approves_an_exception(monkeypatch):
    # The rules catalog names who approves an exception to each rule: Leadership the hours and days-off
    # rules, a program manager most of the rest, and Leadership a program manager's too, in every program (the
    # owner, Dec 21, 2026), never another team's. Fine as booked, Planned this way, is an approval only from them;
    # from anyone else who may say it's fine, it's a review.
    from roundup import catalog, rules
    approver = {rid: catalog.rule(rid).exception_approver for rid in rules.RULE_NAMES if catalog.rule(rid)}
    _pin_sample_week(monkeypatch)
    for role in ("Leadership", "Program manager", "Staff member", C.DISPLAY_ROLE):
        at = run_page(monkeypatch, "conflicts", role)
        assert errors(at) == []
        saves = [b.key for b in at.button if b.key and b.key.startswith("fab-save-cp")]
        if role in ("Staff member", C.DISPLAY_ROLE):
            assert not saves and not [r for r in at.radio if r.key and r.key.startswith("fab-why-")], role
            continue
        assert saves, role
        h = saves[0][len("fab-save-cp"):]
        if "Planned this way" not in at.radio(key=f"fab-why-cp{h}").options:
            continue
        db = at.session_state["_rb_store_sample"]
        before = len(db.rows("overrides"))
        at.radio(key=f"fab-why-cp{h}").set_value("Planned this way")
        at.button(key=f"fab-save-cp{h}").click().run()
        assert errors(at) == []
        made = db.rows("overrides")
        if len(made) > before:
            rid = made.iloc[-1]["rule_id"]
            assert approver[rid] in ({role, "Program manager"} if role == "Leadership" else {role}), (role, rid)
        else:
            assert db.rows("reviews").iloc[-1]["reason"] == "Planned this way"


def test_the_volunteer_team_opens_on_its_own_tab(monkeypatch):
    at = run_page(monkeypatch, "needs", "Volunteer team")
    assert errors(at) == []
    # Wave 20: the team's working list, its urgent spots first, then every short spot as seats.
    assert "Urgent spots to offer (" in _texts(at) and "Volunteer spots to fill" in _texts(at)


@pytest.mark.parametrize("cal", ["groups", "lodge", "interns", "equestrian"])
def test_tailored_program_views_open(monkeypatch, cal):
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": cal})
    assert errors(at) == []
    tabs = [t.label for t in at.tabs]
    want = {"groups": "Plan vs reserved", "lodge": "Turnovers", "interns": "Board", "equestrian": "Does it match?"}
    assert want[cal] in tabs, tabs


def test_the_horse_board_says_when_a_booked_horse_is_out(monkeypatch):
    # The sample plants a horse out for the vet or farrier on Dec 15 that is still booked for a lesson; that older
    # reason reads in today's words (horses_view.reason_words: "Vet or farrier" is "Vet").
    at = run_page(monkeypatch, "programs", "Program manager", {"cal": "equestrian", "day": "2026-12-15"})
    assert errors(at) == []
    text = _texts(at)
    assert "Out · vet" in text and "vet or farrier" not in text
    assert "needs another horse" in text


# ---------------------------------------------------------------------------
# Sign-in on Azure (ROUNDUP_AUTH=azure): the role comes from Entra, never from "View as" or the address
# ---------------------------------------------------------------------------
def _principal(roles: list[str], email: str = "pat.example@example.org", name: str = "Pat Example") -> dict:
    import base64
    import json
    claims = [{"typ": "name", "val": name}] + [{"typ": "roles", "val": r} for r in roles]
    return {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(json.dumps({"claims": claims}).encode()).decode(),
            "X-MS-CLIENT-PRINCIPAL-NAME": email}


def test_with_sign_in_on_nobody_gets_in_without_signing_in(monkeypatch):
    from roundup import auth
    monkeypatch.setenv("ROUNDUP_AUTH", "azure")
    monkeypatch.setattr(auth, "request_headers", lambda: {})
    at = run_page(monkeypatch, "home", query={"as": "leadership"})
    assert errors(at) == []
    assert any("sign in" in e.value.lower() for e in at.error)
    assert not at.sidebar.selectbox  # no "View as" to pick a role with


def test_with_sign_in_on_the_role_comes_from_entra(monkeypatch):
    from roundup import auth
    monkeypatch.setenv("ROUNDUP_AUTH", "azure")
    monkeypatch.setattr(auth, "request_headers", lambda: _principal(["Roundup.ProgramManager"]))
    at = run_page(monkeypatch, "home", query={"as": "leadership"})
    assert errors(at) == []
    assert "View as" not in [s.label for s in at.sidebar.selectbox]
    assert "Viewing as Program manager" in " ".join(m.value for m in at.markdown)
    monkeypatch.setattr(auth, "request_headers", lambda: _principal([]))
    at = run_page(monkeypatch, "home")
    assert errors(at) == []
    assert any("doesn't have a Roundup role" in e.value for e in at.error)


@pytest.mark.parametrize("signed_in", [False, True], ids=["on this computer", "with sign-in on"])
def test_a_page_that_breaks_still_fails_these_tests(monkeypatch, signed_in):
    """app.py runs each page through help.run_page, which shows "This page couldn't load" in place of a page
    that raised. errors() still reports it: here with the details (folded away), and with sign-in on (a deployed
    copy, which never shows them) by that message alone. Neither run changes the error option, which is the
    whole test process's: changed once, it would hide page errors from every test after it."""
    import streamlit as st

    from roundup import auth
    from roundup import help as page_help
    from roundup.views import health

    def broken(ctx):
        raise RuntimeError("an invented failure")

    monkeypatch.setattr(health, "render", broken)
    if signed_in:
        monkeypatch.setenv("ROUNDUP_AUTH", "azure")
        monkeypatch.setattr(auth, "request_headers", lambda: _principal(["Roundup.Leadership"]))
    before = st.get_option("client.showErrorDetails")
    at = run_page(monkeypatch, "health")
    found = errors(at)
    assert page_help.BROKE in found
    assert any("an invented failure" in e for e in found) is not signed_in  # the details only where they show
    assert "Try again" in [b.label for b in at.button]
    assert st.get_option("client.showErrorDetails") == before


# ---------------------------------------------------------------------------
# People Roundup can't match, the shared demo's guardrails, and runs B, D, E and J of
# docs/FUNCTIONAL_REVIEW_2026-12-16.md, each a test that keeps that run's fix in place (some of those runs
# were fixed before these tests were written). The clock is pinned (`pinned`), so nothing here depends on
# the real time of day.
# ---------------------------------------------------------------------------
import re  # noqa: E402
from datetime import datetime  # noqa: E402

PINNED = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning in the sample's weeks
RESET_CODE = "invented-reset-code"


@pytest.fixture
def pinned(monkeypatch):
    from roundup import data
    monkeypatch.setattr(data, "mountain_now", lambda: PINNED)
    monkeypatch.delenv("ROUNDUP_DEMO_RESET_CODE", raising=False)
    return PINNED


def open_as(monkeypatch, page: str, role: str, query: dict | None = None, **state) -> AppTest:
    """run_page, with session values set before the first run (a person picked under "View as")."""
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    for k, v in (query or {}).items():
        at.query_params[k] = v
    if "day" in (query or {}):
        # As a link followed inside a session: its day opens, a day gone by too. A fresh visit opens on today
        # instead (tests/test_today.py).
        at.session_state[ui.RUNS_KEY] = 1
    at.run()
    return at


def again(monkeypatch, at: AppTest, page: str) -> AppTest:
    """Run one browser's page again (the runner reads the page from the environment on every run)."""
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    return at.run()


def _pickers(at: AppTest) -> list[str]:
    return [s.label for s in at.selectbox if s.label in ("Whose schedule", "Whose availability")]


def test_run_e_a_volunteer_sees_their_own_schedule_and_nobody_elses(monkeypatch, pinned):
    """Run E: a volunteer was given a "Whose schedule" picker of every staff member."""
    for page in ("my", "my-availability"):
        at = run_page(monkeypatch, page, "Volunteer")
        assert errors(at) == []
        assert at.session_state["view_volunteer"] and _pickers(at) == [], page
        assert h1s(at)[0].startswith(PAGES[page])


@pytest.mark.parametrize("entra", ["Roundup.Staff", "Roundup.Volunteer"])
def test_run_e_someone_roundup_cant_match_sees_nothing_personal(monkeypatch, pinned, entra):
    """Signed in, but their address isn't on the shared calendars: never a picker of everyone's schedule or
    availability (it used to fall back to one), nothing personal, and a plain word on what happens next."""
    from roundup import auth
    from roundup.views.my_schedule import UNMATCHED
    monkeypatch.setenv("ROUNDUP_AUTH", "azure")
    monkeypatch.setattr(auth, "request_headers",
                        lambda: _principal([entra], email="not.on.a.calendar@example.org", name="Sam Example"))
    for page in ("my", "my-availability", "home"):
        at = run_page(monkeypatch, page)
        assert errors(at) == []
        assert _pickers(at) == [], page
        assert any(UNMATCHED in i.value for i in at.info), page
        assert not at.get("download_button"), page  # no calendar file of anyone's shifts


def test_someone_roundup_cant_match_sees_no_colleagues_hours_on_conflicts():
    """Conflicts (under More pages) scopes a staff member's hits to what's theirs: program and resource
    conflicts, and staff rules (hours, days off, time off) about them, never a colleague's. Someone Roundup
    can't match has no name, so they get no staff-rule hits at all, rather than everyone's."""
    import pandas as pd

    from roundup import rules
    from roundup import ui as rui
    blank = dict.fromkeys(rules.VIOLATION_COLUMNS, "")
    hits = pd.DataFrame([{**blank, "rule_id": "weekly_hours", "subject": "Pat Ember", "event_ids": ["a"]},
                         {**blank, "rule_id": "days_off", "subject": "Sky Larch", "event_ids": ["a"]},
                         {**blank, "rule_id": "vehicle_double_booked", "subject": "V1", "event_ids": ["a"]}])
    shown = pd.DataFrame({"event_id": ["a"]})
    unmatched = rui.View(role="Staff member").scope_violations(hits, shown, pd.DataFrame())
    assert list(unmatched["rule_id"]) == ["vehicle_double_booked"]
    pat = rui.View(role="Staff member", staff_id="pat-ember", staff_name="Pat Ember")
    assert list(pat.scope_violations(hits, shown, pd.DataFrame())["rule_id"]) == ["weekly_hours",
                                                                                    "vehicle_double_booked"]


def _to_do_approve(db, programs: list[str]):
    """To do's own item for what waits for a program manager's yes (key "approve"; None when nothing waits),
    worked out from the same store for the same programs."""
    from dataclasses import replace

    import pandas as pd

    from roundup import data, planning, rules, todo
    from roundup import ui as rui
    snap = data.load_snapshot("sample")
    plans = planning.Plans.from_store(db)
    snap = replace(snap, events=planning.merge(snap.events, plans, snap.staff))
    ctx = rui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=rui.View(role="Program manager", departments=list(programs)),
                      default_day=PINNED.date(), store=db, plans=plans)
    return next((t for t in todo.items(ctx, now=PINNED) if t.key == "approve"), None)


def _approve_tile(at: AppTest) -> tuple[int, str]:
    """Home's To approve (the rail beside a program manager's day, Home round 2): its number ("To approve (3)", none
    when nothing waits) and the line under it, what that is by kind ("1 time-off request · 2 availability
    answers")."""
    texts = [" ".join(re.sub(r"<[^>]+>", " ", str(m.value)).replace(ui.NBSP, " ").split()) for m in at.markdown]
    for i, text in enumerate(texts):
        found = re.search(r"To approve(?: \((\d+)\))?$", text)
        if found and "rb-rail-head" in str(at.markdown[i].value):
            return int(found.group(1) or 0), texts[i + 1] if i + 1 < len(texts) else ""
    raise AssertionError("no To approve on Home")


def test_run_d_time_off_asked_for_counts_on_the_managers_home(monkeypatch, pinned):
    """Run D: the manager's Home tile counted weeks sent in but not time off asked for on its own, and said
    "1 availability answers to approve". It now shows the one count To do, Team availability, Assignments
    and the menu show (avail.waiting_for), in the same words."""
    from roundup import data
    staff = run_page(monkeypatch, "my", "Staff member")
    who = staff.session_state["view_person"]
    dept = data.load_snapshot("sample").staff.set_index("staff_id").loc[who, "department"]
    own = {"programs": C.DEPARTMENT_CALENDARS[dept]}
    before, _ = _approve_tile(open_as(monkeypatch, "home", "Program manager", own))
    [ask] = [b for b in staff.button if b.label == "Ask for time off"]
    again(monkeypatch, ask.click(), "my")
    assert errors(staff) == []
    manager = open_as(monkeypatch, "home", "Program manager", own)
    assert errors(manager) == []
    after, words = _approve_tile(manager)
    assert after == before + 1
    # The time off is named as what it is, with real plurals ("1 time-off request", never "1 ... requests").
    assert "time-off request" in words
    assert not re.search(r"\b1 (availability answers|time-off requests|changes to hours)\b", f"{after} {words}")
    # The same number as To do (Todo.count), and the same kinds in the same words: To do says "Approve 1
    # time-off request", the tile's help "1 time-off request to approve." (or the total first for several kinds).
    item = _to_do_approve(staff.session_state["_rb_store_sample"], [dept])
    assert item is not None and after == item.count
    assert item.title.removeprefix("Approve ") in f"{after} {words}"


def test_run_b_what_staff_send_reaches_a_manager_in_another_browser(monkeypatch, pinned):
    """Run B: each browser kept its own copy of the demo, so the manager never saw the staff member's week."""
    from roundup import avail, data
    from roundup import ui as rui
    staff = run_page(monkeypatch, "my-availability", "Staff member")
    who = staff.session_state["view_person"]
    [off] = [m for m in staff.multiselect if m.label.startswith("Dates you can't make it")]
    off.select(off.options[-1]).run()  # a change: Send waits for one (an untouched week is never sent)
    staff.button(key=f"ma_send_{who}").click().run()
    assert errors(staff) == []
    db = staff.session_state["_rb_store_sample"]
    sent = db.rows("availability_responses", staff_id=who).iloc[-1]
    assert sent["status"] == "proposed"
    # The manager, in a browser of their own (a new session), finds it waiting and approves it. A program
    # manager approves only people in My programs, so theirs is every program here.
    manager = open_as(monkeypatch, "team", "Program manager", view_depts=[])
    assert manager.session_state["_rb_store_sample"] is db
    mine = list(manager.session_state["view_depts"])
    assert not mine or data.load_snapshot("sample").staff.set_index("staff_id").loc[who, "department"] in mine
    manager.selectbox(key="team_dept").set_value("Every program").run()
    assert errors(manager) == []
    keys = {rui.wkey("team_ok", int(sent["id"]), n) for n in range(50)}
    [approve] = [b for b in manager.button if b.key in keys]
    approve.click().run()
    assert errors(manager) == []
    assert db.get("availability_responses", int(sent["id"]))["status"] == "approved"
    # Back in the staff member's browser, it says so.
    again(monkeypatch, staff, "my-availability")
    assert errors(staff) == []
    asked = db.rows("availability_requests").set_index("id").loc[int(sent["request_id"]), "title"]
    card = [m.value for m in staff.markdown if asked in m.value and "rb-chip-status" in m.value]
    assert card and "rb-chip-approved" in card[0] and avail.STATUS_WORDS["approved"] in card[0]


def _sent_of(at: AppTest, title: str) -> tuple[int, int]:
    for m in at.markdown:
        found = re.search(r"<b>(\d+)</b> of (\d+) sent", m.value) if title in m.value else None
        if found:
            return int(found.group(1)), int(found.group(2))
    raise AssertionError(f"no progress shown for {title}")


def test_run_j_a_volunteers_answer_is_saved_at_once_and_counted(monkeypatch, pinned):
    """Run J, the part that works: a volunteer's availability needs no approval and counts at once."""
    from roundup import data
    team = run_page(monkeypatch, "team", "Volunteer team")
    assert errors(team) == []
    db = team.session_state["_rb_store_sample"]
    reqs = db.rows("availability_requests")
    req = reqs[reqs["audience"] == "volunteers"].iloc[0]
    sent, total = _sent_of(team, req["title"])
    responses = db.rows("availability_responses")
    answered = set(responses.loc[responses["request_id"] == int(req["id"]), "staff_id"])
    staff = data.load_snapshot("sample").staff
    sid = next(s for s in staff.loc[staff["role"] == "volunteer"].sort_values("name")["staff_id"] if s not in answered)
    vol = open_as(monkeypatch, "my-availability", "Volunteer", view_volunteer=sid)
    vol.session_state[f"ma_grid_{sid}_{int(req['id'])}"] = {"edited_rows": {"5": {"Morning": True}},
                                                            "added_rows": [], "deleted_rows": []}
    vol.run()  # Saturday mornings ticked: Send never sends an empty week (that takes its own button and a yes)
    vol.button(key=f"ma_send_{sid}").click().run()
    assert errors(vol) == []
    mine = db.rows("availability_responses", staff_id=sid).iloc[-1]
    assert mine["status"] == "approved" and int(mine["request_id"]) == int(req["id"])
    again(monkeypatch, team, "team")
    assert errors(team) == [] and _sent_of(team, req["title"]) == (sent + 1, total)


def test_run_j_no_value_in_the_reminder_list_holds_part_of_a_name(monkeypatch, pinned):
    """Run J: the volunteer reminder list held IDs made from names. Team availability now says how many
    volunteers haven't answered and has no reminder list to download (Roundup has no HandsOn Connect IDs);
    should one come back, no value in it may hold part of a volunteer's name."""
    import streamlit as st

    from roundup import data
    made: list[tuple[str, object]] = []
    real = st.download_button

    def spy(*args, **kwargs):
        made.append((str(args[0] if args else kwargs.get("label", "")),
                     args[1] if len(args) > 1 else kwargs.get("data")))
        return real(*args, **kwargs)

    monkeypatch.setattr(st, "download_button", spy)
    at = run_page(monkeypatch, "team", "Volunteer team")
    assert errors(at) == []
    staff = data.load_snapshot("sample").staff
    parts = {p.lower() for n in staff.loc[staff["role"] == "volunteer", "name"] for p in re.split(r"[\s.\-]+", n)
             if len(p) >= 3}
    for label, body in made:
        if "reminder" in label.lower():
            text = (body.decode("utf-8") if isinstance(body, bytes) else str(body)).lower()
            assert not [p for p in parts if p in text], label


def test_the_demo_says_everyone_sees_the_same_changes_and_hides_start_over_without_a_code(monkeypatch, pinned):
    at = run_page(monkeypatch, "home")
    assert errors(at) == []
    said = " ".join(c.value for c in at.sidebar.caption)
    assert "Everyone using this sample data sees the same changes" in said
    assert "starts over each night and whenever Roundup is updated" in said
    # Roundup is a real tool: the box is "Sample data", and "demo" is nowhere in the sidebar.
    assert "Sample data" in [e.label for e in at.sidebar.expander]
    assert "demo" not in (said + " ".join(e.label for e in at.sidebar.expander)).lower()
    assert "demo_reset" not in {b.key for b in at.button}
    assert "demo_reset_code" not in {t.key for t in at.text_input}


@pytest.mark.parametrize("kept_in", ["secret", "environment"])
def test_starting_the_demo_over_takes_the_reset_code(monkeypatch, pinned, kept_in):
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "home")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    if kept_in == "secret":
        at.secrets["ROUNDUP_DEMO_RESET_CODE"] = RESET_CODE
    else:
        monkeypatch.setenv("ROUNDUP_DEMO_RESET_CODE", RESET_CODE)
    at.run()
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    db.add("assignments", "Program manager", "An invented change", event_id="invented", kind="staff",
           value="nobody", status="draft", created_by_role="Program manager")
    at.text_input(key="demo_reset_code").input("not the code")
    at.button(key="demo_reset").click().run()
    assert errors(at) == []
    # A wrong code changes nothing, and says so.
    assert at.session_state["_rb_store_sample"] is db and "invented" in set(db.rows("assignments")["event_id"])
    assert any("nothing was cleared" in t.value for t in at.toast)
    at.text_input(key="demo_reset_code").input(RESET_CODE)
    at.button(key="demo_reset").click().run()
    assert errors(at) == []
    fresh = at.session_state["_rb_store_sample"]
    assert fresh is not db and "invented" not in set(fresh.rows("assignments")["event_id"])
    assert any("back to its starting schedule" in t.value for t in at.toast)


def test_the_display_role_says_which_address_opens_which_board(monkeypatch, pinned):
    at = run_page(monkeypatch, "home", C.DISPLAY_ROLE)
    assert errors(at) == []
    said = " ".join(c.value for c in at.sidebar.caption)
    assert "`?board=tv`" in said and "every program" in said
    assert "`&programs=rec`" in said and "`?board=ski-tv`" in said
    # Short pieces of address, each kept on one line: a long one broke inside a word at extra-large text.
    import re
    assert max(len(piece) for piece in re.findall(r"`([^`]+)`", said)) <= 16


def test_each_booking_shows_once_on_home_calendar_open_needs_and_program_schedules(monkeypatch):
    """A Salesforce class and the Adventure Schedule session that staffs it are one booking (roundup/twins.py):
    on the sample week every page shows the session, with its sign-ups, and never the Salesforce copy beside it
    (ui.Context.fold_ski)."""
    from datetime import timedelta

    import pandas as pd

    from roundup import data, twins
    from roundup.views import calendar_view
    events = data.load_snapshot("sample").events
    found = twins.pairs(events)
    hidden = {h for ids in found.values() for h in ids}
    starts = dict(zip(events["event_id"], events["start"].dt.date))
    day = pd.Timestamp("2026-12-09").date()
    kept_today = {k for k in found if starts[k] == day}
    hidden_today = {h for k in kept_today for h in found[k]}
    assert kept_today and hidden_today  # the sample week has Recreation classes sold in Salesforce

    def drawn(at) -> str:
        return " ".join(str(m.value) for m in [*at.markdown, *at.html])

    at = run_page(monkeypatch, "home", "Leadership", {"day": day.isoformat()})
    assert errors(at) == []
    assert not [h for h in hidden if h in drawn(at)]
    # Leadership's Whole center opens on its problems (docs/DECISIONS.md), and its next 14 days fold a busy program
    # to one line: Show all, then the day as Time blocks, a box a booking.
    at.button(key="home_chips_all").click().run()
    at.button_group(key="home_view").set_value("Time blocks").run()
    assert errors(at) == []
    page = drawn(at)
    assert all(k in page for k in kept_today) and not [h for h in hidden if h in page]

    seen: list[str] = []
    real = calendar_view.grouped_events
    monkeypatch.setattr(calendar_view, "grouped_events",
                        lambda recs, *a, **k: (seen.extend(r["event_id"] for r in recs), real(recs, *a, **k))[1])
    at = run_page(monkeypatch, "calendar", "Leadership", {"day": day.isoformat()})
    assert errors(at) == []
    assert kept_today <= set(seen) and not set(seen) & hidden and len(seen) == len(set(seen))

    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "rec", "day": day.isoformat()})
    assert errors(at) == []
    week = [day + timedelta(days=i) for i in range(-2, 5)]  # Monday to Sunday
    keys = {str(b.key) for b in at.button}
    assert all(any(k.endswith(ui.wkey(day, kept)) for k in keys) for kept in kept_today)
    assert not [h for h in hidden for d in week if any(k.endswith(ui.wkey(d, h)) for k in keys)]

    at = run_page(monkeypatch, "needs", "Leadership", {"day": day.isoformat()})
    assert errors(at) == []
    titles = {str(t) for df in at.dataframe for col in df.value.columns for t in df.value[col]}
    assert not titles & set(events.loc[events["event_id"].isin(hidden), "title"]) - set(
        events.loc[~events["event_id"].isin(hidden), "title"])
