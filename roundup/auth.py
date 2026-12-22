"""Who is signed in, on NAC's Azure copy behind App Service Authentication ("Easy Auth").

With Authentication turned on in Azure App Service (Microsoft Entra ID, "Require authentication"),
App Service signs each person in before a request reaches Roundup and adds two headers:

- ``X-MS-CLIENT-PRINCIPAL-NAME``: the person's user name (usually their work email).
- ``X-MS-CLIENT-PRINCIPAL``: base64-encoded JSON, ``{"auth_typ": ..., "claims": [{"typ": ..., "val": ...}],
  "name_typ": ..., "role_typ": ...}``. The app roles assigned to the person (or to their groups) in
  the Entra app registration arrive as claims of type ``roles`` or the long ``.../claims/role`` type.

This module only reads those headers. Its functions are pure (no Streamlit import at module level),
so they work on a plain dict as well as on ``st.context.headers``, and the tests need no app.

It is OFF unless the host sets ``ROUNDUP_AUTH=azure`` (``auth_mode()``; ``current_user()`` checks it).
With it on, Roundup trusts these headers, so the app must never be reachable except through App
Service with Authentication on: anyone who can reach it another way could send made-up headers.
See docs/AZURE_DEPLOY.md. The TV board's own address (``?board=``) is drawn before ui.context, so app.py
asks ``board_refusal`` first: nobody signed in, or no Roundup role, sees no board there either.

Admins (app role ``Roundup.Admin``, ``is_admin``) may still pick any role or person under "View as", so the
owner can try Roundup as anyone while testers have real sign-ins. Only the role claims in
``X-MS-CLIENT-PRINCIPAL`` make someone an admin: never the address, another header or anything kept in the
session. ``config.ADMIN_VIEW_AS`` (``ROUNDUP_ADMIN_VIEW_AS=off``) locks admins to their own role too. An
admin's page reloads once their App Service sign-in ends or someone else opens Roundup in the same browser
(``session_check_script``, ``announce_script``), since Streamlit keeps the sign-in a tab opened with until the
tab is reloaded.

Nothing here logs or prints a header, a token or a claim.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

AUTH_ENV = "ROUNDUP_AUTH"
AZURE = "azure"
OFF = "off"

PRINCIPAL_HEADER = "X-MS-CLIENT-PRINCIPAL"
PRINCIPAL_NAME_HEADER = "X-MS-CLIENT-PRINCIPAL-NAME"

# Claim types that carry app roles (Entra v2 tokens say "roles"; v1 and some setups the long URI).
ROLE_CLAIM_TYPES = ("roles", "http://schemas.microsoft.com/ws/2008/06/identity/claims/role")
# Claim types that carry a display name, and a sign-in address, in the order tried.
NAME_CLAIM_TYPES = ("name",)
EMAIL_CLAIM_TYPES = ("preferred_username", "email", "upn",
                     "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
                     "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/upn")

# Entra app-role value (set in the app registration) -> Roundup's "View as" role.
ENTRA_ROLES = {
    "Roundup.Leadership": "Leadership",
    "Roundup.ProgramManager": "Program manager",
    "Roundup.Staff": "Staff member",
    "Roundup.VolunteerTeam": "Volunteer team",
    "Roundup.Lodge": "Lodge & operations",
    "Roundup.Groups": "Group reservations",
    "Roundup.Display": "Display (TV board)",
    "Roundup.Volunteer": "Volunteer",
}
# When someone holds several roles, the first of these wins (most rights first).
ROLE_ORDER = ("Leadership", "Program manager", "Group reservations", "Lodge & operations",
              "Volunteer team", "Staff member", "Volunteer", "Display (TV board)")
# Roundup's admins: an app role of its own, not a "View as" role. An admin picks whom to view Roundup as
# (starting as Leadership); what they change is saved as that role, and the audit log's summary ends ADMIN_MARK.
# The mark is a hint, not proof: it is ordinary text, so free text someone types (a request's title, say) can
# end with it too. The audit log's own column, by_admin (store.Store.BY_ADMIN, set by ui.AdminStore), tells
# admin changes apart for certain.
ADMIN_ROLE = "Roundup.Admin"
ADMIN_MARK = "(admin)"
# Streamlit keeps the sign-in a tab opened with for as long as the tab stays open, so an admin's tab left open
# after signing out, or after someone else signs in at the same browser, would still switch to anyone. An
# admin's page checks often, and whenever it comes back into view, that its App Service sign-in is still there,
# and reloads once it isn't (session_check_script). Every signed-in page also tells the other Roundup tabs in
# the browser whom it was opened for (announce_script: a short tag, signin_key, never a name or address), and an
# admin's page reloads at once when it hears someone else's.
SESSION_CHECK_SECONDS = 30
# Streamlit's own health page: a few bytes, and behind App Service sign-in like every other page of the app.
SESSION_CHECK_PATH = "/_stcore/health"
SIGNIN_CHANNEL = "rb-signin"  # the browser's BroadcastChannel those tags go over (same site, same browser only)

_ENTRA_ROLES_FOLDED = {k.casefold(): v for k, v in ENTRA_ROLES.items()}
_MAX_PRINCIPAL_CHARS = 64_000  # a real principal is a few KB; refuse anything absurd before decoding


@dataclass
class User:
    """The signed-in person, as App Service Authentication describes them."""
    name: str                       # display name (falls back to the email when there is none)
    email: str                      # the sign-in name, usually the work email
    roles: list[str] = field(default_factory=list)  # Entra app-role values, e.g. "Roundup.Leadership"


def auth_mode(env: Mapping[str, str] | None = None) -> str:
    """``"azure"`` when the host sets ROUNDUP_AUTH=azure, otherwise ``"off"`` (the default)."""
    value = (os.environ if env is None else env).get(AUTH_ENV, "")
    return AZURE if str(value or "").strip().lower() == AZURE else OFF


def header(headers: Mapping[str, str] | None, name: str) -> str:
    """One request header, whatever the case of its name; ``""`` when it isn't there.

    Works on ``st.context.headers`` (already case-insensitive) and on a plain dict."""
    if not headers:
        return ""
    try:
        value = headers.get(name)
    except Exception:  # noqa: BLE001 - an odd mapping: fall back to looking at every item
        value = None
    if value is None:
        wanted = name.casefold()
        for key, val in headers.items():
            if str(key).casefold() == wanted:
                value = val
                break
    return str(value).strip() if value is not None else ""


def decode_principal(value: str) -> dict | None:
    """The JSON inside ``X-MS-CLIENT-PRINCIPAL``, or None when it isn't valid base64 JSON."""
    text = (value or "").strip()
    if not text or len(text) > _MAX_PRINCIPAL_CHARS:
        return None
    text += "=" * (-len(text) % 4)
    try:
        raw = base64.b64decode(text.replace("-", "+").replace("_", "/"), validate=True)
        principal = json.loads(raw.decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError, RecursionError):
        return None
    return principal if isinstance(principal, dict) else None


def _claims(principal: dict) -> list[tuple[str, str]]:
    items = principal.get("claims")
    out: list[tuple[str, str]] = []
    for claim in items if isinstance(items, list) else []:
        if isinstance(claim, dict) and isinstance(claim.get("typ"), str) and isinstance(claim.get("val"), str):
            out.append((claim["typ"], claim["val"].strip()))
    return out


def _first(claims: list[tuple[str, str]], types: tuple[str, ...]) -> str:
    for wanted in types:
        for typ, val in claims:
            if typ == wanted and val:
                return val
    return ""


def signed_in_user(headers: Mapping[str, str] | None) -> User | None:
    """The person App Service signed in, from the request headers; None when there's no valid principal.

    Reads the headers only: it doesn't check ROUNDUP_AUTH (``current_user`` does)."""
    principal = decode_principal(header(headers, PRINCIPAL_HEADER))
    if principal is None:
        return None
    claims = _claims(principal)
    role_types = ROLE_CLAIM_TYPES + tuple(t for t in [principal.get("role_typ")] if isinstance(t, str) and t)
    name_types = tuple(t for t in [principal.get("name_typ")] if isinstance(t, str) and t)
    roles: list[str] = []
    for typ, val in claims:
        if typ in role_types and val and val not in roles:
            roles.append(val)
    email = header(headers, PRINCIPAL_NAME_HEADER) or _first(claims, EMAIL_CLAIM_TYPES) or _first(claims, name_types)
    name = _first(claims, NAME_CLAIM_TYPES) or email
    if not (name or email):
        return None
    return User(name=name, email=email, roles=roles)


def roundup_role(user: User | None) -> str | None:
    """The Roundup "View as" role for a signed-in person: their highest Roundup.* app role, or None."""
    if user is None:
        return None
    held = {_ENTRA_ROLES_FOLDED[r.casefold()] for r in user.roles if r.casefold() in _ENTRA_ROLES_FOLDED}
    return next((role for role in ROLE_ORDER if role in held), None)


def is_admin(user: User | None) -> bool:
    """Does this signed-in person hold Roundup's admin app role? Only their role claims count."""
    return user is not None and any(r.casefold() == ADMIN_ROLE.casefold() for r in user.roles)


def may_view_as_anyone(user: User | None, enabled: bool) -> bool:
    """May this signed-in person pick any role or person under "View as"? Only an admin, and only while
    ``enabled`` (``config.ADMIN_VIEW_AS``) is on. Everyone else keeps the role Entra gives them."""
    return bool(enabled) and is_admin(user)


def admin_summary(summary: str) -> str:
    """An audit-log summary for a change an admin made while viewing as a role: it ends "(admin)". The log's
    role column holds the role they viewed as; their name and email are never added. A hint, not proof
    (see ADMIN_MARK); the log's by_admin column is the record: a summary built from free text can end "(admin)"
    without an admin."""
    text = str(summary or "").rstrip()
    if text.endswith(ADMIN_MARK):
        return text
    return f"{text} {ADMIN_MARK}" if text else ADMIN_MARK


def signin_key(user: User | None) -> str:
    """A short one-way tag for whom a page was opened for ("" for nobody): the same person always gets the same
    tag, and someone else a different one. Pages carry this tag (announce_script), never the name or address."""
    if user is None:
        return ""
    who = (user.email or user.name or "").strip().casefold()
    return hashlib.sha256(f"roundup-signin:{who}".encode("utf-8")).hexdigest()[:16] if who else ""


_ANNOUNCE_JS = """<script>
(function () {
  // A signed-in Roundup page on the Azure copy tells the other Roundup tabs in this browser whom it was opened
  // for: a short tag, never a name or address. An admin's tab left open here reloads when it hears someone else's.
  if (window.__rbSignIn) return;
  window.__rbSignIn = true;
  try { window.__rbSignIn = new window.BroadcastChannel(__CHANNEL__); window.__rbSignIn.postMessage(__WHO__); }
  catch (e) {}
})();
</script>"""


def announce_script(key: str) -> str:
    """The script every signed-in page carries on the Azure copy while admin viewing is on (``ui.inject_css``):
    once per page, it sends ``key`` (signin_key) to the other Roundup tabs in this browser, so an admin's tab
    opened by someone else reloads (session_check_script). Nothing leaves the browser."""
    return _ANNOUNCE_JS.replace("__CHANNEL__", json.dumps(SIGNIN_CHANNEL)).replace("__WHO__", json.dumps(str(key)))


_SESSION_CHECK_JS = """<script>
(function () {
  // An admin's tab on the Azure copy. Streamlit keeps the sign-in a tab opened with, so reload once App Service
  // sign-in has ended (signed out, or timed out) or someone else has opened Roundup in this browser: the next
  // person here then meets the sign-in page, or their own view, instead of an admin's open tab.
  if (window.__rbSessionCheck) return;
  window.__rbSessionCheck = true;
  var me = __WHO__, url = __URL__, every = __MS__, key = 'rbSessionReloadAt', busy = false, gone = false;
  function stamp() { try { return Number(window.sessionStorage.getItem(key) || 0); } catch (e) { return 0; } }
  function ended() {
    if (gone) return;
    gone = true;
    // Reloaded for this a moment ago and still here: the page itself opened signed in, so this check can't be
    // trusted on this browser. Stop rather than reload again and again.
    if (new Date().getTime() - stamp() < 120000) return;
    try { window.sessionStorage.setItem(key, String(new Date().getTime())); } catch (e) {}
    document.documentElement.style.visibility = 'hidden';  // nothing left to click while it reloads
    window.location.reload();
  }
  function check() {
    if (busy || gone || !window.fetch) return;
    busy = true;
    // Signed in: the page answers. Signed out: App Service sends the browser to sign in (a redirect) or
    // refuses (401 or 403). Offline, or the app restarting: try again next time.
    window.fetch(url, {redirect: 'manual', cache: 'no-store', credentials: 'same-origin'}).then(function (r) {
      busy = false;
      if (r.type === 'opaqueredirect' || r.status === 401 || r.status === 403) { ended(); }
      else if (r.ok) { try { window.sessionStorage.removeItem(key); } catch (e) {} }
    }, function () { busy = false; });
  }
  // Another Roundup page opened in this browser says whom it's for: someone else's tag means someone else
  // has signed in here since this tab opened.
  try {
    var ch = new window.BroadcastChannel(__CHANNEL__);
    ch.onmessage = function (e) { if (me && e && typeof e.data === 'string' && e.data !== me) { ended(); } };
    window.__rbSessionCheck = ch;
  } catch (e) {}
  window.setInterval(check, every);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) { check(); } });
  window.addEventListener('focus', check);
})();
</script>"""


def session_check_script(who: str = "", seconds: int = SESSION_CHECK_SECONDS, path: str = SESSION_CHECK_PATH) -> str:
    """The script an admin's page carries on the Azure copy (``ui.inject_css``), so a tab left open can't be used
    to view as anyone. Every ``seconds``, and whenever the tab comes back into view, it asks for ``path`` and
    reloads the page once App Service answers that nobody is signed in; and it reloads at once when another
    Roundup page in this browser announces a tag other than ``who`` (the admin's signin_key: someone else has
    signed in). It sends no header of its own and reads no claim, name or address."""
    return (_SESSION_CHECK_JS.replace("__WHO__", json.dumps(str(who)))
            .replace("__CHANNEL__", json.dumps(SIGNIN_CHANNEL))
            .replace("__URL__", json.dumps(str(path)))
            .replace("__MS__", str(max(5, int(seconds)) * 1000)))


def request_headers() -> Mapping[str, str]:
    """This Streamlit request's headers (empty outside a Streamlit session). Streamlit is imported here only."""
    try:
        import streamlit as st
        return st.context.headers or {}
    except Exception:  # noqa: BLE001 - no Streamlit session (tests, command line)
        return {}


def current_user(headers: Mapping[str, str] | None = None, env: Mapping[str, str] | None = None) -> User | None:
    """The signed-in person when ROUNDUP_AUTH=azure, else None (sign-in is off by default).

    ``headers`` defaults to this Streamlit request's headers."""
    if auth_mode(env) != AZURE:
        return None
    return signed_in_user(request_headers() if headers is None else headers)


# What a page says to someone Roundup shows nothing: every page (ui._sidebar_view, ui._signed_in_view) and the TV
# board's own address (board_refusal) say it in these words.
SIGN_IN_FIRST = "Please sign in with your NAC account to use Roundup."


def no_role_words(user: User) -> str:
    """What someone signed in without a Roundup role reads: whom they're signed in as, and whom to ask."""
    return (f"You're signed in as {user.name or user.email}, but your account doesn't have a Roundup role yet. "
            "Ask the Roundup administrator to add you to one of the Roundup roles in Microsoft Entra.")


def board_refusal(user: User | None, admin_view_as: bool, env: Mapping[str, str] | None = None) -> str:
    """Why the TV board's own address (``?board=tv``, ``?board=ski-tv``) shows nothing, in the words every page
    says it; ``""`` when the board may show. app.py draws the board before ui.context, which asks this of every
    other page, so it asks here first (CLAUDE.md rule 6). ``user``: current_user(); ``admin_view_as``:
    config.ADMIN_VIEW_AS.

    Sign-in off (this computer, the public sample copy): ``""``, as for every page. On: nobody signed in, or someone
    with no Roundup role who may not view as anyone, is refused. Any Roundup role may see the board, Display
    included, and so may an admin while admin viewing is on. The words carry no schedule, count or other name."""
    if auth_mode(env) != AZURE:
        return ""
    if user is None:
        return SIGN_IN_FIRST
    if roundup_role(user) is None and not may_view_as_anyone(user, admin_view_as):
        return no_role_words(user)
    return ""
