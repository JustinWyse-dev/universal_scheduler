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
See docs/AZURE_DEPLOY.md.

Admins (app role ``Roundup.Admin``, ``is_admin``) may still pick any role or person under "View as", so the
owner can try Roundup as anyone while testers have real sign-ins. Only the role claims in
``X-MS-CLIENT-PRINCIPAL`` make someone an admin: never the address, another header or anything kept in the
session. ``config.ADMIN_VIEW_AS`` (``ROUNDUP_ADMIN_VIEW_AS=off``) locks admins to their own role too.

Nothing here logs or prints a header, a token or a claim.
"""
from __future__ import annotations

import base64
import binascii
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
ADMIN_ROLE = "Roundup.Admin"
ADMIN_MARK = "(admin)"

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
    role column holds the role they viewed as; their name and email are never added."""
    text = str(summary or "").rstrip()
    if text.endswith(ADMIN_MARK):
        return text
    return f"{text} {ADMIN_MARK}" if text else ADMIN_MARK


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
