"""Every page opens without an error, for every "View as" role, in sample mode only.

The app runs headless through Streamlit's AppTest. data/raw/ is pointed at an empty folder first, so
these tests can never read real data even on a computer that has a snapshot.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C

RUNNER = str(Path(__file__).resolve().parent / "apps" / "page_runner.py")
# url_path -> the words its one h1 starts with
PAGES = {"home": "Home", "calendar": "Calendar", "programs": "Program schedules", "needs": "Open needs",
         "my": "My schedule", "my-availability": "My availability", "team": "Team availability",
         "assign": "Assignments", "prepare": "Prepare files", "availability": "Booking",
         "sales": "Sales", "conflicts": "Conflicts", "staff": "Staff & hours", "resources": "Vehicles & rooms",
         "health": "About the data"}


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
    at.run()
    return at


def errors(at: AppTest) -> list[str]:
    return [str(e.value)[:300] for e in at.exception]


def h1s(at: AppTest) -> list[str]:
    """The page's top-level headings, from st.title or ui.show_title's <h1>."""
    import re
    found = [t.value for t in at.title]
    for m in at.markdown:
        found += [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<h1[^>]*>(.*?)</h1>", m.value, flags=re.S)]
    return found


@pytest.mark.parametrize("page", PAGES)
def test_every_page_opens(monkeypatch, page):
    at = run_page(monkeypatch, page)
    assert errors(at) == []
    heads = h1s(at)
    assert len(heads) == 1 and heads[0].startswith(PAGES[page]), heads


@pytest.mark.parametrize("role", C.VIEW_ROLES)
@pytest.mark.parametrize("page", ["home", "programs", "needs", "conflicts", "my", "my-availability", "team",
                                  "assign", "prepare"])
def test_every_role_opens_its_main_pages(monkeypatch, page, role):
    assert errors(run_page(monkeypatch, page, role)) == []


def _html(at: AppTest) -> str:
    return "".join(str(getattr(e, "proto", "")) for e in at.get("html"))


def test_tv_board_opens_on_its_own_address(monkeypatch):
    at = run_page(monkeypatch, "home", query={"board": "ski-tv", "day": "2026-12-12"})
    assert errors(at) == []
    page = _html(at)
    assert 'id=\\"rb-tv\\"' in page
    assert "Saturday, December 12" in page and "Sample data" in page
    assert not at.sidebar.selectbox  # no "View as" on the TV: nothing to click
    assert h1s(at) == []  # the board's own heading is inside it, not the app's page title


@pytest.mark.parametrize("page", ["home", "programs"])
def test_display_role_sees_only_the_board(monkeypatch, page):
    at = run_page(monkeypatch, page, C.DISPLAY_ROLE)
    assert errors(at) == []
    page_html = _html(at)
    # The whole schedule, live: when Roundup last changed (the invented schedule's own date isn't shown).
    assert "in Roundup" in page_html and "Every program" in page_html and "Schedule as of" not in page_html
    assert h1s(at) == []  # no page of the app, only the board


def test_every_program_board_follows_the_address(monkeypatch):
    at = run_page(monkeypatch, "home", query={"board": "tv", "programs": "equestrian"})
    assert errors(at) == []
    page_html = _html(at)
    assert 'id=\\"rb-tv\\"' in page_html and "Equestrian" in page_html
    assert not at.sidebar.selectbox  # nothing to click on the wall


def test_the_assignments_note_says_the_demo_is_shared(monkeypatch):
    from types import SimpleNamespace

    from roundup.views import assign
    ctx = SimpleNamespace(snap=SimpleNamespace(mode="sample"))
    assert "everyone using this demo sees your changes" in assign.mode_note(ctx)
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    assert "nobody else sees them" in assign.mode_note(ctx)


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
    at = run_page(monkeypatch, "assign", "Program manager")
    assert errors(at) == []
    labels = [b.label for b in at.button]
    # Each of the seed's drafts can be published (publishing all at once is for My programs only, from today on:
    # tests/test_approvals_count.py).
    assert "Publish" in labels
    assert "draft" in _texts(at)
    # Availability waiting for approval is on Team availability, linked from here.
    assert any("waiting for approval" in str(pl.proto) for pl in at.get("page_link"))
    at = run_page(monkeypatch, "assign", "Leadership")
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
    at = run_page(monkeypatch, "assign", query={"as": "manager"})
    assert errors(at) == []
    assert at.session_state["view_role"] == "Program manager"
    assert "Publish" in [b.label for b in at.button]  # only a role that publishes sees drafts
    at = run_page(monkeypatch, "home", query={"as": "not-a-role"})
    assert errors(at) == [] and at.session_state["view_role"] == "Leadership"


def test_a_staff_member_asks_for_time_off_and_a_manager_approves_it(monkeypatch):
    at = run_page(monkeypatch, "my", "Staff member")
    who = at.session_state["view_person"]
    [ask] = [b for b in at.button if b.label == "Ask for time off"]
    ask.click().run()
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    mine = db.rows("availability_exceptions", staff_id=who)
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


def test_a_program_manager_makes_a_file_and_old_data_is_refused(monkeypatch):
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
    # A day later the same file is refused until the data is refreshed.
    at.toggle(key="prep_pretend").set_value(True).run()
    assert errors(at) == []
    assert at.button(key="cr-make").disabled and at.button(key="hoc-make").disabled
    assert "Can't make this file yet" in _texts(at)


def test_only_the_right_roles_can_make_files(monkeypatch):
    at = run_page(monkeypatch, "prepare", "Leadership")
    assert errors(at) == []
    keys = {b.key for b in at.button}
    assert not {"cr-make", "hoc-make"} & keys and "you can look" in _texts(at)
    at = run_page(monkeypatch, "prepare", "Volunteer team")
    assert errors(at) == []
    keys = {b.key for b in at.button}
    assert "hoc-make" in keys and "cr-make" not in keys


def test_a_program_manager_approves_and_withdraws_an_exception(monkeypatch):
    at = run_page(monkeypatch, "conflicts", "Program manager")
    assert errors(at) == []
    approve = [b for b in at.button if b.label == "Approve as an exception"]
    assert approve
    approve[0].click().run()
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    made = db.rows("overrides")
    assert len(made) == 1 and made.iloc[0]["status"] == "active"
    assert made.iloc[0]["approved_by_role"] == "Program manager"
    assert db.rows("audit_log").iloc[-1]["table_name"] == "overrides"
    # Still listed, under Allowed, with a way to take it back.
    at.segmented_control(key="conf_show").set_value(["Allowed"]).run()
    assert errors(at) == []
    withdraw = [b for b in at.button if b.label == "Withdraw the approval"]
    assert len(withdraw) == 1
    withdraw[0].click().run()
    assert errors(at) == []
    assert db.get("overrides", int(made.iloc[0]["id"]))["status"] == "withdrawn"


def test_only_the_named_approver_sees_the_approve_button(monkeypatch):
    # The rules catalog names who approves an exception to each rule: Leadership the hours and days-off
    # rules, a program manager most of the rest. Each button's spoken name says which rule it is for.
    from roundup import catalog, rules
    approver = {r.name: r.exception_approver for r in catalog.rules().values()}
    approver.update({rules.rule_name(rid): catalog.rule(rid).exception_approver for rid in rules.WEEKLY_RULES})
    for role in ("Leadership", "Program manager", "Staff member", C.DISPLAY_ROLE):
        at = run_page(monkeypatch, "conflicts", role)
        assert errors(at) == []
        approve = [b for b in at.button if b.label == "Approve as an exception"]
        if role in ("Staff member", C.DISPLAY_ROLE):
            assert not approve, role
            continue
        assert approve, role
        spoken = at.session_state["_rb_btn_names"]
        for b in approve:
            rule = spoken[b.key].split(": ", 1)[1].rsplit(", ", 1)[0]
            assert approver[rule] == role, (role, rule)


def test_the_volunteer_team_opens_on_its_own_tab(monkeypatch):
    at = run_page(monkeypatch, "needs", "Volunteer team")
    assert errors(at) == []
    assert "Spots to fill" in _texts(at) or any("Spots to fill" in list(df.value.columns) for df in at.dataframe)


@pytest.mark.parametrize("cal", ["groups", "lodge", "interns", "equestrian"])
def test_tailored_program_views_open(monkeypatch, cal):
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": cal})
    assert errors(at) == []
    tabs = [t.label for t in at.tabs]
    want = {"groups": "Plan vs reserved", "lodge": "Turnovers", "interns": "Board", "equestrian": "Sheet and GoMeddo"}
    assert want[cal] in tabs, tabs


def test_the_horse_board_says_when_a_booked_horse_is_out(monkeypatch):
    # The sample plants a horse out for the vet or farrier on Dec 15 that is still booked for a lesson.
    at = run_page(monkeypatch, "programs", "Program manager", {"cal": "equestrian", "day": "2026-12-15"})
    assert errors(at) == []
    text = _texts(at)
    assert "Out · vet or farrier" in text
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
