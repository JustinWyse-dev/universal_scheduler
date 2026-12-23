"""Reading App Service Authentication headers (roundup/auth.py), and admins who may view as anyone.
Invented people only."""
from __future__ import annotations

import base64
import html
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from roundup import auth

from .test_pages import errors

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
    db.state_added_later = "kept in step"  # a cache the store keeps for itself, say: shared, never a stale copy
    assert face.state_added_later == "kept in step"
    del db.state_added_later
    assert ui.admin_store(face) is face and ui.admin_store(None) is None
    duty = dict(kind="barn", day="2026-12-09", start_time="08:00", end_time="09:00")
    face.add("duties", "Program manager", "Added Barn chores, Wed Dec 9", title="Barn chores", **duty)
    db.add("duties", "Program manager", "Added Opening, Wed Dec 9", title="Opening", **duty)
    log = db.rows("audit_log")
    assert list(log["role"]) == ["Program manager", "Program manager"]  # the role viewed as, never more
    assert list(log["summary"]) == ["Added Barn chores, Wed Dec 9 (admin)", "Added Opening, Wed Dec 9"]
    assert list(log["by_admin"]) == [1, 0]  # the log's own column: only the admin's line
    with pytest.raises(rstore.NotAllowed):  # rights are the viewed-as role's: a staff member adds no duty
        face.add("duties", "Staff member", "Added Closing", title="Closing", **duty)


def test_every_audit_line_goes_through_store_audit():
    """AdminStore marks an admin's changes by overriding Store._audit. A write that put its line in the audit
    log any other way would lose the mark without a word, so there is no other way."""
    import inspect
    from roundup import store as rstore
    assert inspect.getsource(rstore).count("INTO audit_log") == 1
    assert "INSERT INTO audit_log" in inspect.getsource(rstore.Store._audit)


def test_volunteers_are_numbered_not_named_where_names_are_off(monkeypatch):
    """Real data names volunteers only with SHOW_VOLUNTEER_NAMES on. "View as" follows the same rule: off, a
    volunteer picked there is "Volunteer" in the header and in their calendar file, never their name."""
    from types import SimpleNamespace

    from roundup import config as C
    from roundup import ui
    from roundup.views import my_schedule
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", False)
    assert ui.volunteer_names_shown("sample") and not ui.volunteer_names_shown("real")
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", True)
    assert ui.volunteer_names_shown("real")
    hidden = ui.View(role="Volunteer", staff_id="v9", staff_name="Wren Example", admin=True, hide_name=True)
    assert hidden.label == "Volunteer" and hidden.viewing_as == "Admin viewing as Volunteer"
    assert my_schedule._person(SimpleNamespace(view=hidden)) == ("v9", "Volunteer")
    named = ui.View(role="Volunteer", staff_id="v9", staff_name="Wren Example", admin=True)
    assert named.viewing_as == "Admin viewing as Volunteer · Wren E."
    assert my_schedule._person(SimpleNamespace(view=named)) == ("v9", "Wren Example")


def test_waiting_for_approval_never_names_a_numbered_volunteer():
    """My schedule's "Waiting for approval" says whose each request is (assign.asker). An admin viewing as a
    numbered volunteer (names off) gets "A volunteer" there, as everyone else does, never the name."""
    from types import SimpleNamespace

    from roundup import ui
    from roundup.views import assign
    names = {"v9": "Wren Example", "s1": "Pat Example"}

    def as_(view):
        return SimpleNamespace(view=view, volunteer_ids={"v9"}, staff_name=lambda sid: names.get(sid, sid))

    hidden = ui.View(role="Volunteer", staff_id="v9", staff_name="Wren Example", admin=True, hide_name=True)
    assert assign.asker(as_(hidden), "v9") == "A volunteer"
    row = {"staff_id": "v9", "day": "2026-12-16", "start_time": "", "end_time": "", "kind": "off"}
    said = assign.proposal_text(as_(hidden), row, "availability_exceptions")
    assert said.startswith("A volunteer: Time off") and "Wren" not in said
    # Unchanged: a volunteer whose name may show sees their own; anyone else sees "A volunteer", and staff by name.
    assert assign.asker(as_(ui.View(role="Volunteer", staff_id="v9", staff_name="Wren Example")), "v9") == "Wren Example"
    manager = as_(ui.View(role="Program manager"))
    assert assign.asker(manager, "v9") == "A volunteer" and assign.asker(manager, "s1") == "Pat Example"


def test_a_sign_in_tag_is_short_one_way_and_the_same_for_the_same_person():
    """What a page says about whom it was opened for (auth.signin_key): never a name or an address."""
    pat = auth.signin_key(auth.User("Pat Example", "pat.example@example.org", [ADMIN]))
    assert len(pat) == 16 and all(c in "0123456789abcdef" for c in pat)
    assert pat == auth.signin_key(auth.User("Pat E.", " Pat.Example@Example.org ", ["Roundup.Staff"]))  # same person
    assert pat != auth.signin_key(auth.User("Sam Sample", "sam.sample@example.org", [ADMIN]))
    assert auth.signin_key(None) == "" and auth.signin_key(auth.User("Wren Example", "", [])) != ""


def test_the_page_scripts_only_ask_whether_the_app_still_answers_and_carry_no_name():
    """The scripts an admin's page carries: the sign-in check asks for Streamlit's health page without following a
    redirect, and reloads once App Service answers that nobody is signed in, or once another Roundup page in this
    browser announces someone else's tag. They send and read no header, claim, name or address, set themselves up
    once per page, and can't reload over and over (tests below run them)."""
    me = auth.signin_key(auth.signed_in_user(headers(ADMIN)))
    js = auth.session_check_script(me)
    assert js.startswith("<script>") and js.rstrip().endswith("</script>")
    assert '"/_stcore/health"' in js and "redirect: 'manual'" in js and "cache: 'no-store'" in js
    assert "opaqueredirect" in js and "r.status === 401" in js and "r.status === 403" in js
    assert "window.location.reload()" in js and "visibility = 'hidden'" in js
    assert "visibilitychange" in js and "'focus'" in js and "window.__rbSessionCheck" in js
    assert "sessionStorage" in js and "120000" in js  # reloaded a moment ago and still here: stop, never loop
    assert "setInterval(check, every)" in js and f"every = {auth.SESSION_CHECK_SECONDS * 1000}" in js
    assert f"me = {json.dumps(me)}" in js and json.dumps(auth.SIGNIN_CHANNEL) in js and "e.data !== me" in js
    assert 0 < auth.SESSION_CHECK_SECONDS <= 60
    told = auth.announce_script(me)
    assert "window.__rbSignIn" in told and "postMessage(" + json.dumps(me) + ")" in told
    assert json.dumps(auth.SIGNIN_CHANNEL) in told and "__rbSessionCheck" not in told
    for script in (js, told):
        assert "X-MS" not in script and "headers" not in script and "claims" not in script
        assert "@" not in script and "Pat" not in script and "example" not in script
        assert "__WHO__" not in script and "__CHANNEL__" not in script
    assert "__URL__" not in js and "__MS__" not in js
    assert "every = 5000" in auth.session_check_script(me, seconds=1)  # never more often than every 5 seconds


def test_only_an_admins_page_checks_its_sign_in_and_every_signed_in_page_says_whom_it_is_for(monkeypatch):
    from roundup import config as C
    from roundup import ui
    monkeypatch.setattr(C, "ADMIN_VIEW_AS", True)
    monkeypatch.setattr(auth, "request_headers", lambda: headers(ADMIN))
    monkeypatch.delenv(auth.AUTH_ENV, raising=False)
    assert ui._admin_session_check() == ""  # sign-in off: this computer and the public demo
    monkeypatch.setenv(auth.AUTH_ENV, "azure")
    me = auth.signin_key(auth.current_user())
    assert ui._admin_session_check() == auth.announce_script(me) + auth.session_check_script(me)
    for roles in (["Roundup.Leadership"], ["Roundup.Staff"], []):  # no check, but they say whom they're for
        monkeypatch.setattr(auth, "request_headers", lambda roles=roles: headers(*roles))
        assert ui._admin_session_check() == auth.announce_script(auth.signin_key(auth.current_user()))
    monkeypatch.setattr(auth, "request_headers", lambda: {})  # nobody signed in
    assert ui._admin_session_check() == ""
    monkeypatch.setattr(auth, "request_headers", lambda: headers(ADMIN))
    monkeypatch.setattr(C, "ADMIN_VIEW_AS", False)  # admins locked to their own role: nothing on any page
    assert ui._admin_session_check() == ""


# The page scripts themselves, run in Windows Script Host's JScript with a made-up browser: no network, no real
# clock. fresh() makes a new page; answer() queues what the health page answers next; tick() is the timer.
CSCRIPT = shutil.which("cscript")
_BROWSER_JS = r"""
var NOW = 1797000000000;
Date = function () { return { getTime: function () { return NOW; } }; };
var out = [], CHANNELS, STORE, TIMERS, WIN, DOC, QUEUE, ASKED, RELOADED, window, document;
function say(s) { out.push(s); }
function Channel(name) { this.name = name; this.onmessage = null; CHANNELS.push(this); }
Channel.prototype.postMessage = function (data) {
  say('posted ' + data);
  for (var i = 0; i < CHANNELS.length; i++) {
    if (CHANNELS[i] !== this && CHANNELS[i].name === this.name && CHANNELS[i].onmessage) {
      CHANNELS[i].onmessage({data: data});
    }
  }
};
function fresh(stamp) {
  CHANNELS = []; STORE = {}; TIMERS = []; WIN = {}; DOC = {}; QUEUE = []; ASKED = 0; RELOADED = 0;
  if (stamp) { STORE.rbSessionReloadAt = String(stamp); }
  window = {
    sessionStorage: {getItem: function (k) { return STORE.hasOwnProperty(k) ? STORE[k] : null; },
                     setItem: function (k, v) { STORE[k] = String(v); },
                     removeItem: function (k) { delete STORE[k]; }},
    fetch: function (url, o) {
      ASKED += 1;
      if (url !== '/_stcore/health' || o.redirect !== 'manual' || o.credentials !== 'same-origin') { say('bad ask'); }
      var next = QUEUE.shift();
      return {then: function (ok, bad) { if (next === 'offline') { bad(new Error('offline')); } else { ok(next); } }};
    },
    location: {reload: function () { RELOADED += 1; }},
    setInterval: function (f, ms) { TIMERS.push(f); if (ms !== 30000) { say('every ' + ms); } },
    addEventListener: function (t, f) { if (!WIN[t]) { WIN[t] = []; } WIN[t].push(f); },
    BroadcastChannel: Channel
  };
  document = {hidden: false, documentElement: {style: {visibility: ''}},
              addEventListener: function (t, f) { if (!DOC[t]) { DOC[t] = []; } DOC[t].push(f); }};
}
function fire(list) { for (var i = 0; list && i < list.length; i++) { list[i](); } }
function tick() { fire(TIMERS); }
function answer(r) { QUEUE.push(r); }
var OK = {type: 'basic', status: 200, ok: true}, GONE = {type: 'opaqueredirect', status: 0, ok: false};
function show(name) {
  say(name + ': asked ' + ASKED + ', reloaded ' + RELOADED + ', hidden ' +
      (document.documentElement.style.visibility === 'hidden' ? 'yes' : 'no'));
}
fresh(NOW - 600000); eval(CHECK); eval(CHECK); answer(OK); tick();
say('signed in: timers ' + TIMERS.length + ', stamp ' + (STORE.rbSessionReloadAt ? 'kept' : 'cleared'));
answer(GONE); tick(); tick(); show('signed out');
fresh(); eval(CHECK); answer({type: 'basic', status: 401, ok: false}); tick(); show('401');
fresh(); eval(CHECK); answer({type: 'basic', status: 403, ok: false}); tick(); show('403');
fresh(); eval(CHECK); answer({type: 'basic', status: 503, ok: false}); tick(); answer('offline'); tick();
answer(OK); tick(); show('restarting, offline, then signed in');
fresh(); eval(CHECK); document.hidden = true; fire(DOC.visibilitychange); show('hidden tab');
document.hidden = false; answer(GONE); fire(DOC.visibilitychange); show('back in view');
fresh(); eval(CHECK); answer(GONE); fire(WIN.focus); show('focus');
fresh(NOW - 30000); eval(CHECK); answer(GONE); tick(); answer(GONE); tick(); show('reloaded a moment ago');
fresh(NOW - 600000); eval(CHECK); answer(GONE); tick(); show('reloaded long ago');
fresh(); eval(CHECK); eval(MINE); show('my own new tab');
window.__rbSignIn = false; eval(THEIRS); show('someone else signs in');
fresh(); eval(CHECK); CHANNELS[0].onmessage({data: 42}); CHANNELS[0].onmessage(null); show('odd messages');
fresh(); eval(MINE); eval(MINE); say('announced: channels ' + CHANNELS.length);
fresh(); window.BroadcastChannel = undefined; eval(MINE); eval(CHECK); answer(GONE); tick(); show('no channels');
fresh(); window.fetch = undefined; eval(CHECK); tick(); show('no fetch');
WScript.Echo(out.join('\n'));
"""


def _js_text(script: str) -> str:
    """A page script as a JScript string literal."""
    body = script.replace("<script>", "").replace("</script>", "")
    return '"' + body.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "\\n") + '"'


def _jscript(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run([CSCRIPT, "//nologo", "//E:jscript", str(path)], capture_output=True, text=True, timeout=60)


@pytest.mark.skipif(CSCRIPT is None, reason="runs the page scripts in Windows Script Host, which only Windows has")
def test_an_admins_tab_reloads_once_its_sign_in_ends_or_someone_else_signs_in(tmp_path):
    probe = tmp_path / "probe.js"
    probe.write_text("WScript.Echo('ready');", encoding="ascii")
    if _jscript(probe).stdout.strip() != "ready":
        pytest.skip("Windows Script Host is turned off on this computer")
    me = auth.signin_key(auth.signed_in_user(headers(ADMIN)))
    them = auth.signin_key(auth.User("Sam Sample", "sam.sample@example.org", ["Roundup.Staff"]))
    page = tmp_path / "browser.js"
    page.write_text(f"var CHECK = {_js_text(auth.session_check_script(me))};\n"
                    f"var MINE = {_js_text(auth.announce_script(me))};\n"
                    f"var THEIRS = {_js_text(auth.announce_script(them))};\n" + _BROWSER_JS, encoding="ascii")
    run = _jscript(page)
    assert run.returncode == 0 and run.stderr.strip() == ""
    assert run.stdout.splitlines() == [
        "signed in: timers 1, stamp cleared",  # set up once however often the page draws it
        "signed out: asked 2, reloaded 1, hidden yes",  # App Service sends the browser to sign in: once, no more
        "401: asked 1, reloaded 1, hidden yes",
        "403: asked 1, reloaded 1, hidden yes",
        "restarting, offline, then signed in: asked 3, reloaded 0, hidden no",
        "hidden tab: asked 0, reloaded 0, hidden no",
        "back in view: asked 1, reloaded 1, hidden yes",
        "focus: asked 1, reloaded 1, hidden yes",
        "reloaded a moment ago: asked 1, reloaded 0, hidden no",  # still signed out after a reload: stop
        "reloaded long ago: asked 1, reloaded 1, hidden yes",
        f"posted {me}",
        "my own new tab: asked 0, reloaded 0, hidden no",
        f"posted {them}",
        "someone else signs in: asked 0, reloaded 1, hidden yes",
        "odd messages: asked 0, reloaded 0, hidden no",
        f"posted {me}",
        "announced: channels 1",  # once per page
        "no channels: asked 1, reloaded 1, hidden yes",  # an older browser still gets the sign-in check
        "no fetch: asked 0, reloaded 0, hidden no",
    ]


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
        assert errors(at) == []  # with sign-in on, a page that broke shows no details: errors() still says so
        return at
    return run


def _text(at) -> str:
    return " ".join(m.value for m in at.markdown)


def _picks(at) -> list[str]:
    return [s.label for s in at.sidebar.selectbox]


def _html(at) -> str:
    """Every st.html block on the page (styles and scripts), as sent to the browser."""
    return "".join(str(getattr(e, "proto", "")) for e in at.get("html"))


def _shown(at) -> str:
    """The words on the page and in the sidebar: text, headings, captions, notes, buttons and picker choices.
    Styles are no words (ui.inject_css draws the page's frame first, in a text block of its own)."""
    parts = [m.value for m in at.markdown if not str(m.value).startswith("<style")] + [c.value for c in at.caption]
    for kind in ("title", "header", "subheader", "info", "warning", "success", "error"):
        parts += [str(e.value) for e in at.get(kind)]
    parts += [b.label for b in at.button] + [o for s in at.selectbox for o in s.options]
    return " ".join(parts)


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
    # The page reloads once their sign-in ends or someone else signs in here (auth.session_check_script), and
    # says whom it is for by a tag, never the address.
    scripts = _html(at)
    assert "__rbSessionCheck" in scripts and "__rbSignIn" in scripts
    assert auth.signin_key(auth.signed_in_user(headers(ADMIN))) in scripts and "pat.example@" not in scripts
    at.selectbox(key="view_role").set_value("Staff member").run()
    assert errors(at) == []
    name = _sample_name(at.session_state["view_person"])
    # A no-break space before the "·": a narrow header never starts a line with it.
    assert html.escape(f"Admin viewing as Staff member\u00a0· {name}") in _text(at)


@pytest.mark.parametrize("role,shown", [("Roundup.Staff", "Staff member"), ("Roundup.Leadership", "Leadership")])
def test_everyone_else_stays_locked(azure, role, shown):
    """No "View as", whatever the address says or the session holds: the role is the principal's."""
    at = azure("home", [role], state={"view_role": "Program manager"}, query={"as": "manager"})
    assert "View as" not in _picks(at)
    assert f"Viewing as {shown}" in _text(at) and "Admin viewing" not in _text(at)
    assert not any("(admin)" in c.value for c in at.sidebar.caption)
    # Nothing to switch, so no sign-in check on the page; it only says whom it is for, so an admin's tab left
    # open in the same browser reloads.
    assert "__rbSessionCheck" not in _html(at) and "__rbSignIn" in _html(at)


def test_no_role_and_nobody_signed_in_still_see_nothing(azure):
    at = azure("home", [], state={"view_role": "Leadership"})
    assert any("doesn't have a Roundup role" in e.value for e in at.error) and not at.sidebar.selectbox
    assert "__rbSignIn" in _html(at) and "__rbSessionCheck" not in _html(at)  # an admin's old tab here reloads
    at = azure("home", None, query={"as": "leadership"})
    assert any("sign in" in e.value.lower() for e in at.error) and not at.sidebar.selectbox
    assert "__rbSignIn" not in _html(at)


def test_the_setting_off_locks_an_admin_too(azure, monkeypatch):
    from roundup import config as C
    monkeypatch.setattr(C, "ADMIN_VIEW_AS", False)
    at = azure("home", [ADMIN, "Roundup.ProgramManager"], state={"view_role": "Leadership"})
    assert "View as" not in _picks(at)
    assert "Viewing as Program manager" in _text(at) and "Admin viewing" not in _text(at)
    assert "__rbSessionCheck" not in _html(at) and "__rbSignIn" not in _html(at)  # no admin tabs to look after
    at = azure("home", [ADMIN])  # an admin with no Roundup role of their own: nothing, as for anyone
    assert any("doesn't have a Roundup role" in e.value for e in at.error) and not at.sidebar.selectbox


def test_an_admins_change_is_saved_as_the_role_viewed_as_and_marked(azure):
    at = azure("my", [ADMIN, "Roundup.Leadership"], state={"view_role": "Staff member"})
    who = at.session_state["view_person"]
    assert "Admin viewing as Staff member" in _text(at)
    at.button(key="my-o-save").click().run()  # "Ask for time off", as that staff member
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    last = db.rows("audit_log").iloc[-1]
    assert last["role"] == "Staff member" and last["table_name"] == "availability_exceptions"
    assert last["summary"].endswith("(admin)")
    assert "example.org" not in last["summary"] and "Pat Example" not in last["summary"]
    # The row this press added: whatever time off the seed (or an earlier test) gave this person stays out of it.
    asked = db.get("availability_exceptions", int(last["record_id"]))
    assert asked["staff_id"] == who and asked["status"] == "proposed" and asked["proposed_by_role"] == "Staff member"


def test_an_admin_sees_no_volunteers_name_where_names_are_off(azure, monkeypatch):
    """The Azure copy reads real data, where volunteers are named only with SHOW_VOLUNTEER_NAMES on. An admin
    viewing as a volunteer there picks "Volunteer 1", "Volunteer 2"..., the header says "Admin viewing as
    Volunteer" and Home doesn't greet them by name: nothing for a screenshot to carry off."""
    from roundup import config as C
    from roundup import data, people, ui
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", False)
    # As real data is treated with names off; this test itself reads only the invented sample.
    monkeypatch.setattr(ui, "volunteer_names_shown", lambda mode: False)
    at = azure("home", [ADMIN], state={"view_role": "Volunteer"})
    choices = at.selectbox(key="view_volunteer").options
    assert choices and choices == [f"Volunteer {n}" for n in range(1, len(choices) + 1)]
    staff = data.load_snapshot("sample").staff
    vols = staff[staff["role"] == "volunteer"]
    vols = dict(zip(vols["staff_id"], vols["name"]))
    me = vols[at.session_state["view_volunteer"]]
    page = _shown(at)
    assert "Admin viewing as Volunteer" in page and "Admin viewing as Volunteer\u00a0·" not in page
    assert "Admin viewing as Volunteer ·" not in page
    assert "Today" in page and f"Today, {me.split()[0]}" not in page
    assert [n for n in vols.values() if n in page or people.short_name(n) in page] == []


def test_a_staff_member_roundup_cant_match_sees_nothing_of_the_center(azure, monkeypatch):
    """The cp2 review: signed in as a staff member whose address isn't on the shared calendars, Calendar showed the
    whole center (colleagues' bookings and time off, volunteers' names) with Download, and Conflicts had 48 items to
    review. Their view holds nothing now, as a volunteer's does (ui.View.scope), and Calendar, Conflicts and My
    schedule say why in the words Home and My availability use (my_schedule.UNMATCHED): no calendar, nothing to
    review, and no file to download (a calendar file or a CSV, not even an empty one)."""
    from roundup import data, ui
    from roundup.views.my_schedule import UNMATCHED

    from .test_approvals_count import captured_downloads
    snap = data.load_snapshot("sample")
    assert ui.staff_for_email(snap.staff, "pat.example@example.org") is None  # the fake sign-in matches nobody
    assert ui.View(role="Staff member").scope(snap.events, snap.staff).empty
    got = captured_downloads(monkeypatch)
    for page in ("calendar", "conflicts", "my"):
        at = azure(page, ["Roundup.Staff"], query={"day": "2026-12-09"})
        assert "Viewing as Staff member" in _text(at), page
        assert [str(i.value) for i in at.info] == [UNMATCHED], page
        assert len([m for m in at.markdown if "<h1" in str(m.value)] + list(at.title)) == 1, page  # its title
        assert "rb-kpi-n" not in _text(at) and not at.get("download_button"), page  # no tiles, no Download
    assert got == []


def test_a_volunteer_roundup_cant_match_gets_no_calendar_no_conflicts_and_the_same_words(azure, monkeypatch):
    """A signed-in volunteer whose address matches nobody: Calendar and Conflicts stay closed to volunteers
    (ui.MENU_HIDE, app.page_closed: "This page is for ..."), My schedule says my_schedule.UNMATCHED, and no page hands
    over a file."""
    from roundup.views.my_schedule import UNMATCHED

    from .test_approvals_count import captured_downloads
    got = captured_downloads(monkeypatch)
    for page in ("calendar", "conflicts"):
        at = azure(page, ["Roundup.Volunteer"])
        assert "This page is for" in _shown(at) and "rb-kpi-n" not in _text(at), page
    at = azure("my", ["Roundup.Volunteer"])
    assert [str(i.value) for i in at.info] == [UNMATCHED]
    assert got == []


# ---------------------------------------------------------------------------
# The TV board's own address (?board=tv, ?board=ski-tv) asks what every page asks (CLAUDE.md rule 6). It is drawn
# before ui.context, so app.py asks auth.board_refusal first.
# ---------------------------------------------------------------------------
BOARDS = ["tv", "ski-tv"]


def _board_drawn(at) -> bool:
    """The board itself (the block holding #rb-tv) is on the page."""
    return 'id=\\"rb-tv\\"' in _html(at)


def _last_on_page(at) -> str:
    """The last element on the page itself (styles alone go to a container of their own, not the page)."""
    return str(getattr(list(at.main.children.values())[-1], "proto", ""))


def test_the_boards_refusal_follows_the_sign_in_and_the_role():
    """auth.board_refusal, without an app. Sign-in off: nothing to refuse, as on every page. On: nobody signed in,
    and someone with no Roundup role who may not view as anyone, are refused; any Roundup role (Display included)
    may see the board, and so may an admin while admin viewing is on."""
    on, off = {auth.AUTH_ENV: "azure"}, {}
    no_role, admin = auth.signed_in_user(headers()), auth.signed_in_user(headers(ADMIN))
    assert auth.board_refusal(None, True, off) == auth.board_refusal(no_role, False, off) == ""
    assert auth.board_refusal(None, True, on) == auth.SIGN_IN_FIRST
    assert auth.board_refusal(no_role, True, on) == auth.no_role_words(no_role)
    assert auth.board_refusal(admin, True, on) == ""
    assert auth.board_refusal(admin, False, on) == auth.no_role_words(admin)  # admin viewing off: a role is needed
    for entra in auth.ENTRA_ROLES:
        user = auth.signed_in_user(headers(entra))
        assert auth.board_refusal(user, True, on) == auth.board_refusal(user, False, on) == "", entra
    # Plain words that carry the person's own name and whom to ask, and nothing from the schedule.
    assert auth.SIGN_IN_FIRST == "Please sign in with your NAC account to use Roundup."
    assert auth.no_role_words(no_role) == (
        "You're signed in as Pat Example, but your account doesn't have a Roundup role yet. Ask the Roundup "
        "administrator to add you to one of the Roundup roles in Microsoft Entra.")
    unnamed = auth.User(name="", email="lee.sample@example.org", roles=[])
    assert auth.no_role_words(unnamed).startswith("You're signed in as lee.sample@example.org, but")


def test_every_page_refuses_in_the_same_words_as_the_board(azure):
    """auth's copy of the refusal words says what ui.context says on every other page, word for word, so the
    board's address and Home refuse alike (until one place holds the words)."""
    at = azure("home", None)
    assert [e.value for e in at.error] == [auth.SIGN_IN_FIRST]
    at = azure("home", [])
    assert [e.value for e in at.error] == [auth.no_role_words(auth.signed_in_user(headers()))]


@pytest.mark.parametrize("board", BOARDS)
def test_nobody_signed_in_sees_no_board(azure, board):
    from roundup import config as C
    at = azure("home", None, query={"board": board})
    assert not _board_drawn(at)
    # Roundup's name and the refusal, nothing more: no board, no name, no count, nothing in a sidebar.
    assert _shown(at) == f"{C.APP_NAME} {auth.SIGN_IN_FIRST}"
    assert [t.value for t in at.title] == [C.APP_NAME] and not at.sidebar.selectbox
    assert "__rbSignIn" not in _html(at)  # nobody for the page to say it was opened for


@pytest.mark.parametrize("board", BOARDS)
def test_no_roundup_role_sees_no_board(azure, board):
    from roundup import config as C
    at = azure("home", ["SomeOtherApp.Admin"], query={"board": board})
    words = auth.no_role_words(auth.signed_in_user(headers("SomeOtherApp.Admin")))
    assert "doesn't have a Roundup role yet" in words
    assert not _board_drawn(at) and _shown(at) == f"{C.APP_NAME} {words}"
    # As on every page, a signed-in page says whom it was opened for, by a tag only: an admin's tab here reloads.
    # Last on the page, under the refusal, so it moves nothing.
    scripts = _html(at)
    assert "__rbSignIn" in scripts and "__rbSessionCheck" not in scripts and "pat.example@" not in scripts
    assert "__rbSignIn" in _last_on_page(at)


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("roles", [["Roundup.Display"], [ADMIN]], ids=["display", "admin"])
def test_the_display_role_and_an_admin_see_the_board(azure, board, roles):
    at = azure("home", roles, query={"board": board})
    assert _board_drawn(at) and not at.error and not at.title
    assert not at.sidebar.selectbox  # still only the board: no "View as" on the wall, for an admin either
    # Whom the page was opened for, by a tag (an admin's tab left open in this browser reloads), never the name or
    # address; and no sign-in check of its own: the board has no "View as" to look after.
    scripts = _html(at)
    assert auth.signin_key(auth.signed_in_user(headers(*roles))) in scripts and "__rbSignIn" in scripts
    assert "__rbSessionCheck" not in scripts and "pat.example@" not in scripts and "Pat Example" not in scripts
    assert "__rbSignIn" in _last_on_page(at)  # after the board, so the wall doesn't move


@pytest.mark.parametrize("role", ["Roundup.Staff", "Roundup.Volunteer", "Roundup.Leadership"])
def test_any_roundup_role_sees_the_board(azure, role):
    at = azure("home", [role], query={"board": "tv"})
    assert _board_drawn(at) and not at.error


def test_with_admin_viewing_off_an_admin_needs_a_roundup_role_for_the_board(azure, monkeypatch):
    from roundup import config as C
    monkeypatch.setattr(C, "ADMIN_VIEW_AS", False)
    at = azure("home", [ADMIN], query={"board": "tv"})
    assert not _board_drawn(at)
    assert [e.value for e in at.error] == [auth.no_role_words(auth.signed_in_user(headers(ADMIN)))]
    at = azure("home", [ADMIN, "Roundup.Display"], query={"board": "tv"})
    assert _board_drawn(at) and not at.error
    assert "__rbSignIn" not in _html(at)  # admin viewing off: no admin tabs to look after, so no tag (as on every page)
