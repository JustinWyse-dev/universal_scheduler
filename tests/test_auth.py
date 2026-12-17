"""Reading App Service Authentication headers (roundup/auth.py), and admins who may view as anyone.
Invented people only."""
from __future__ import annotations

import base64
import html
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from roundup import auth

ROLE_URI = "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"
ADMIN = auth.ADMIN_ROLE
ROOT = Path(__file__).resolve().parents[1]
RUNNER = str(ROOT / "tests" / "apps" / "page_runner.py")
TODAY = datetime(2026, 12, 9, 10, 0)  # a Wednesday the sample data covers: no test here reads the real clock


def principal(*roles: str, role_typ: str = "roles", name: str = "Pat Example",
              email: str = "pat.example@example.org", **extra) -> str:
    claims = [{"typ": "name", "val": name}, {"typ": "preferred_username", "val": email}]
    claims += [{"typ": role_typ, "val": r} for r in roles]
    body = {"auth_typ": "aad", "claims": claims, "name_typ": "name", "role_typ": role_typ, **extra}
    return base64.b64encode(json.dumps(body).encode("utf-8")).decode("ascii")


def headers(*roles: str, **kw) -> dict[str, str]:
    return {auth.PRINCIPAL_HEADER: principal(*roles, **kw), auth.PRINCIPAL_NAME_HEADER: "pat.example@example.org"}


def test_decodes_name_email_and_roles():
    user = auth.signed_in_user(headers("Roundup.Staff", "Roundup.Lodge"))
    assert user == auth.User(name="Pat Example", email="pat.example@example.org",
                             roles=["Roundup.Staff", "Roundup.Lodge"])


@pytest.mark.parametrize("role_typ", ["roles", ROLE_URI])
def test_roles_claim_either_type(role_typ):
    user = auth.signed_in_user(headers("Roundup.ProgramManager", role_typ=role_typ))
    assert user.roles == ["Roundup.ProgramManager"]
    assert auth.roundup_role(user) == "Program manager"


def test_roles_claim_named_by_role_typ_only():
    """App Service names the role claim type in role_typ; a type outside the usual two still counts."""
    user = auth.signed_in_user(headers("Roundup.Display", role_typ="custom_roles"))
    assert auth.roundup_role(user) == "Display (TV board)"


def test_header_names_any_case():
    raw = {k.lower(): v for k, v in headers("Roundup.Groups").items()}
    user = auth.signed_in_user(raw)
    assert user.email == "pat.example@example.org"
    assert auth.roundup_role(user) == "Group reservations"
    assert auth.header({"x-ms-client-principal-name": " sam.sample@example.org "}, "X-MS-Client-Principal-Name") \
        == "sam.sample@example.org"


def test_name_header_preferred_for_email_and_name_falls_back():
    raw = {auth.PRINCIPAL_HEADER: base64.b64encode(json.dumps(
        {"auth_typ": "aad", "claims": [{"typ": "roles", "val": "Roundup.Staff"}]}).encode()).decode(),
        auth.PRINCIPAL_NAME_HEADER: "lee.sample@example.org"}
    user = auth.signed_in_user(raw)
    assert user.name == user.email == "lee.sample@example.org"


@pytest.mark.parametrize("roles,expected", [
    (["Roundup.Staff", "Roundup.Leadership", "Roundup.Display"], "Leadership"),
    (["Roundup.Volunteer", "Roundup.ProgramManager"], "Program manager"),
    (["Roundup.Staff", "Roundup.Groups"], "Group reservations"),
    (["Roundup.VolunteerTeam", "Roundup.Lodge"], "Lodge & operations"),
    (["Roundup.Staff", "Roundup.VolunteerTeam"], "Volunteer team"),
    (["Roundup.Display", "Roundup.Staff"], "Staff member"),
    (["Roundup.Display", "Roundup.Volunteer"], "Volunteer"),
    (["Roundup.Display"], "Display (TV board)"),
    (["SomeOtherApp.Admin", "Roundup.Volunteer"], "Volunteer"),
])
def test_highest_role_wins(roles, expected):
    assert auth.roundup_role(auth.User("Pat Example", "pat.example@example.org", roles)) == expected


def test_every_entra_role_maps_to_a_ranked_view_role():
    from roundup import config as C

    assert set(auth.ENTRA_ROLES.values()) == set(auth.ROLE_ORDER) == set(C.VIEW_ROLES)
    assert len(auth.ROLE_ORDER) == len(set(auth.ROLE_ORDER))


def test_no_roundup_role_is_none():
    assert auth.roundup_role(auth.signed_in_user(headers())) is None
    assert auth.roundup_role(auth.signed_in_user(headers("SomeOtherApp.Admin"))) is None
    assert auth.roundup_role(None) is None


@pytest.mark.parametrize("raw", [None, {}, {"Host": "roundup.example.org"},
                                 {auth.PRINCIPAL_NAME_HEADER: "pat.example@example.org"}])
def test_no_principal_header_is_none(raw):
    assert auth.signed_in_user(raw) is None


@pytest.mark.parametrize("value", [
    "not base64 at all!",
    "abc",                                                        # wrong length
    base64.b64encode(b"\xff\xfe not utf-8").decode(),
    base64.b64encode(b"{not json").decode(),
    base64.b64encode(b'["a list", "not an object"]').decode(),
    base64.b64encode(b'{"claims": 5}').decode(),                  # no usable claims and no name
    "A" * 100_000,                                                # far too long to be real
], ids=["not-base64", "wrong-length", "not-utf8", "not-json", "json-list", "no-claims", "too-long"])
def test_malformed_principal_is_none(value):
    assert auth.signed_in_user({auth.PRINCIPAL_HEADER: value}) is None


def test_unpadded_and_urlsafe_base64_accepted():
    value = principal("Roundup.Leadership").rstrip("=").replace("+", "-").replace("/", "_")
    assert auth.roundup_role(auth.signed_in_user({auth.PRINCIPAL_HEADER: value})) == "Leadership"


def test_off_by_default(monkeypatch):
    monkeypatch.delenv(auth.AUTH_ENV, raising=False)
    assert auth.auth_mode() == "off"
    assert auth.current_user(headers("Roundup.Leadership")) is None


@pytest.mark.parametrize("value,mode", [("azure", "azure"), (" Azure ", "azure"), ("", "off"),
                                        ("on", "off"), ("true", "off"), ("entra", "off")])
def test_auth_mode_reads_the_setting(value, mode):
    assert auth.auth_mode({auth.AUTH_ENV: value}) == mode


def test_current_user_when_on(monkeypatch):
    monkeypatch.setenv(auth.AUTH_ENV, "azure")
    user = auth.current_user(headers("Roundup.Volunteer"))
    assert auth.roundup_role(user) == "Volunteer"
    assert auth.current_user({}) is None


def test_no_streamlit_at_import_and_nothing_printed(capsys):
    """The module is pure: importing it pulls in no Streamlit, and reading headers prints nothing."""
    import importlib
    import subprocess

    code = "import sys, roundup.auth; print('streamlit' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=str(importlib.import_module("roundup.config").ROOT), check=True)
    assert out.stdout.strip() == "False"
    auth.signed_in_user(headers("Roundup.Staff"))
    auth.signed_in_user({auth.PRINCIPAL_HEADER: "garbage"})
    assert capsys.readouterr() == ("", "")


# ---------------------------------------------------------------------------
# Admins (app role Roundup.Admin) may view as anyone; everyone else stays locked to their own role
# ---------------------------------------------------------------------------
def test_the_admin_role_is_its_own_not_a_view_role():
    assert ADMIN == "Roundup.Admin" and ADMIN not in auth.ENTRA_ROLES
    only_admin = auth.signed_in_user(headers(ADMIN))
    assert auth.is_admin(only_admin) and auth.roundup_role(only_admin) is None
    both = auth.signed_in_user(headers("Roundup.Staff", "roundup.admin"))  # any case, as for every role
    assert auth.is_admin(both) and auth.roundup_role(both) == "Staff member"


@pytest.mark.parametrize("roles", [[], ["Roundup.Leadership"], ["SomeOtherApp.Admin"], ["Roundup.Administrator"],
                                   ["Admin"], ["Roundup.Admin.Extra"]])
def test_only_the_admin_role_makes_an_admin(roles):
    assert not auth.is_admin(auth.User("Pat Example", "pat.example@example.org", roles))
    assert not auth.is_admin(None)


def test_viewing_as_anyone_needs_the_admin_role_and_the_setting():
    admin, staff = auth.signed_in_user(headers(ADMIN)), auth.signed_in_user(headers("Roundup.Leadership"))
    assert auth.may_view_as_anyone(admin, True)
    assert not auth.may_view_as_anyone(admin, False)
    assert not auth.may_view_as_anyone(staff, True)
    assert not auth.may_view_as_anyone(None, True)


def test_no_other_header_or_claim_makes_an_admin():
    """Only a role claim in the principal header App Service sets counts. Made-up headers, an admin's address in
    the name header, or "Roundup.Admin" in a claim that isn't a role leave a staff member a staff member."""
    raw = headers("Roundup.Staff")
    raw.update({"X-Roundup-Admin": "1", "X-Roundup-Role": ADMIN, "X-MS-CLIENT-PRINCIPAL-ROLES": ADMIN,
                "X-MS-CLIENT-PRINCIPAL-IDP": ADMIN, auth.PRINCIPAL_NAME_HEADER: "admin@example.org"})
    user = auth.signed_in_user(raw)
    assert not auth.is_admin(user) and auth.roundup_role(user) == "Staff member"
    body = {"auth_typ": "aad", "name_typ": "name", "role_typ": "roles",
            "claims": [{"typ": "name", "val": ADMIN}, {"typ": "groups", "val": ADMIN},
                       {"typ": "preferred_username", "val": ADMIN}, {"typ": "roles", "val": "Roundup.Staff"}]}
    user = auth.signed_in_user({auth.PRINCIPAL_HEADER: base64.b64encode(json.dumps(body).encode()).decode()})
    assert not auth.is_admin(user) and auth.roundup_role(user) == "Staff member"


def test_an_admins_change_is_marked_in_the_summary_and_nothing_more():
    assert auth.admin_summary("Asked for time off, Wed Dec 9") == "Asked for time off, Wed Dec 9 (admin)"
    assert auth.admin_summary("Asked for time off (admin)") == "Asked for time off (admin)"  # never twice
    assert auth.admin_summary("") == "(admin)"


def test_the_admin_setting_is_on_unless_turned_off():
    """ROUNDUP_ADMIN_VIEW_AS reaches config.ADMIN_VIEW_AS: unset or blank is on; anything but on, 1, true or
    yes turns it off (a typo locks admins rather than opening "View as")."""
    cases = {None: True, "": True, "on": True, "1": True, "TRUE": True, " yes ": True,
             "off": False, "0": False, "false": False, "no": False, "disabled": False}
    code = ("import importlib, json, os, sys\n"
            "import roundup.config as C\n"
            "out = []\n"
            "for v in json.loads(sys.argv[1]):\n"
            "    os.environ.pop('ROUNDUP_ADMIN_VIEW_AS', None) if v is None else os.environ.update(ROUNDUP_ADMIN_VIEW_AS=v)\n"
            "    out.append(importlib.reload(C).ADMIN_VIEW_AS)\n"
            "print(json.dumps(out))\n")
    run = subprocess.run([sys.executable, "-c", code, json.dumps(list(cases))], capture_output=True, text=True,
                         cwd=str(ROOT), check=True)
    assert json.loads(run.stdout) == list(cases.values())


def test_the_header_words():
    from roundup import ui
    admin = ui.View(role="Staff member", staff_id="s1", staff_name="Rowan Drift", admin=True)
    assert admin.viewing_as == "Admin viewing as Staff member · Rowan Drift"
    assert ui.View(role="Program manager", departments=["Recreation"]).viewing_as == \
        "Viewing as Program manager · Recreation"
    assert ui.View(role="Leadership", admin=True).viewing_as == "Admin viewing as Leadership"


def test_an_admins_store_is_the_same_store_and_marks_only_the_log(tmp_path, monkeypatch):
    from roundup import data
    from roundup import store as rstore
    from roundup import ui
    monkeypatch.setattr(data, "mountain_now", lambda: TODAY)
    db = rstore.Store.open("sample", seed=tmp_path / "no-seed.json")  # an empty store
    face = ui.admin_store(db)
    assert isinstance(face, rstore.Store) and face is not db
    assert face.conn is db.conn and face._lock is db._lock  # one store: writes take turns with everyone's
    assert ui.admin_store(face) is face and ui.admin_store(None) is None
    duty = dict(kind="barn", day="2026-12-09", start_time="08:00", end_time="09:00")
    face.add("duties", "Program manager", "Added Barn chores, Wed Dec 9", title="Barn chores", **duty)
    db.add("duties", "Program manager", "Added Opening, Wed Dec 9", title="Opening", **duty)
    log = db.rows("audit_log")
    assert list(log["role"]) == ["Program manager", "Program manager"]  # the role viewed as, never more
    assert list(log["summary"]) == ["Added Barn chores, Wed Dec 9 (admin)", "Added Opening, Wed Dec 9"]
    with pytest.raises(rstore.NotAllowed):  # rights are the viewed-as role's: a staff member adds no duty
        face.add("duties", "Staff member", "Added Closing", title="Closing", **duty)


# The app itself, with sign-in on and fake principal headers (sample data, the clock pinned).
@pytest.fixture
def azure(monkeypatch, tmp_path):
    """Run a page as the person in fake principal headers: run(page, roles) (roles=None: nobody signed in)."""
    from roundup import config as C
    from roundup import data
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data, even on a computer that has some
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(C, "ADMIN_VIEW_AS", True)
    monkeypatch.setattr(data, "mountain_now", lambda: TODAY)
    monkeypatch.setenv(auth.AUTH_ENV, "azure")

    def run(page: str, roles: list[str] | None, state: dict | None = None, query: dict | None = None):
        from streamlit.testing.v1 import AppTest
        monkeypatch.setattr(auth, "request_headers", lambda: {} if roles is None else headers(*roles))
        monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
        at = AppTest.from_file(RUNNER, default_timeout=120)
        for k, v in (state or {}).items():
            at.session_state[k] = v
        for k, v in (query or {}).items():
            at.query_params[k] = v
        at.run()
        assert [str(e.value)[:300] for e in at.exception] == []
        return at
    return run


def _text(at) -> str:
    return " ".join(m.value for m in at.markdown)


def _picks(at) -> list[str]:
    return [s.label for s in at.sidebar.selectbox]


def _sample_name(staff_id: str) -> str:
    from roundup import data
    staff = data.load_snapshot("sample").staff
    return dict(zip(staff["staff_id"], staff["name"]))[staff_id]


def test_an_admin_views_as_anyone_starting_as_leadership(azure):
    from roundup import config as C
    at = azure("home", [ADMIN], query={"as": "staff"})  # the address picks no role on Azure, for an admin either
    assert "View as" in _picks(at) and at.session_state["view_role"] == "Leadership"
    assert at.selectbox(key="view_role").options == C.VIEW_ROLES
    assert "Admin viewing as Leadership" in _text(at)
    assert any("Pat Example" in m.value and "Admin" in m.value for m in at.sidebar.markdown)
    assert any("marked (admin) in the change log" in c.value for c in at.sidebar.caption)  # told before they act
    at.selectbox(key="view_role").set_value("Staff member").run()
    assert not at.exception
    name = _sample_name(at.session_state["view_person"])
    assert html.escape(f"Admin viewing as Staff member · {name}") in _text(at)


@pytest.mark.parametrize("role,shown", [("Roundup.Staff", "Staff member"), ("Roundup.Leadership", "Leadership")])
def test_everyone_else_stays_locked(azure, role, shown):
    """No "View as", whatever the address says or the session holds: the role is the principal's."""
    at = azure("home", [role], state={"view_role": "Program manager"}, query={"as": "manager"})
    assert "View as" not in _picks(at)
    assert f"Viewing as {shown}" in _text(at) and "Admin viewing" not in _text(at)
    assert not any("(admin)" in c.value for c in at.sidebar.caption)


def test_no_role_and_nobody_signed_in_still_see_nothing(azure):
    at = azure("home", [], state={"view_role": "Leadership"})
    assert any("doesn't have a Roundup role" in e.value for e in at.error) and not at.sidebar.selectbox
    at = azure("home", None, query={"as": "leadership"})
    assert any("sign in" in e.value.lower() for e in at.error) and not at.sidebar.selectbox


def test_the_setting_off_locks_an_admin_too(azure, monkeypatch):
    from roundup import config as C
    monkeypatch.setattr(C, "ADMIN_VIEW_AS", False)
    at = azure("home", [ADMIN, "Roundup.ProgramManager"], state={"view_role": "Leadership"})
    assert "View as" not in _picks(at)
    assert "Viewing as Program manager" in _text(at) and "Admin viewing" not in _text(at)
    at = azure("home", [ADMIN])  # an admin with no Roundup role of their own: nothing, as for anyone
    assert any("doesn't have a Roundup role" in e.value for e in at.error) and not at.sidebar.selectbox


def test_an_admins_change_is_saved_as_the_role_viewed_as_and_marked(azure):
    at = azure("my", [ADMIN, "Roundup.Leadership"], state={"view_role": "Staff member"})
    who = at.session_state["view_person"]
    assert "Admin viewing as Staff member" in _text(at)
    at.button(key="my-o-save").click().run()  # "Ask for time off", as that staff member
    assert not at.exception
    db = at.session_state["_rb_store_sample"]
    asked = db.rows("availability_exceptions", staff_id=who)
    assert list(asked["status"]) == ["proposed"] and list(asked["proposed_by_role"]) == ["Staff member"]
    last = db.rows("audit_log").iloc[-1]
    assert last["role"] == "Staff member" and last["table_name"] == "availability_exceptions"
    assert last["summary"].endswith("(admin)")
    assert "example.org" not in last["summary"] and "Pat Example" not in last["summary"]
