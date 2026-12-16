"""Reading App Service Authentication headers (roundup/auth.py). Invented people only."""
from __future__ import annotations

import base64
import json
import sys

import pytest

from roundup import auth

ROLE_URI = "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"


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
