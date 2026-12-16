"""LiveReader contract tests, against a fake transport with invented JSON. Nothing touches a network.

Also the rule that Roundup can't write to Salesforce: the package may send exactly one kind of
request besides GET, the POST in SalesforceHttp.token() that asks for a sign-in token.
"""
from __future__ import annotations

import ast
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from roundup import config as C
from roundup.salesforce import live, smoke
from roundup.salesforce.live import ApiLimitNear, Connection, LiveReader, SalesforceError, SalesforceHttp
from roundup.salesforce.mapping import parse_mapping

PACKAGE = Path(__file__).resolve().parents[1] / "roundup" / "salesforce"
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body if body is not None else {}, headers or {}

    def json(self):
        return self._body


class FakeTransport:
    """Answers from a script: a list of (match, response) consumed in order per matching request."""

    def __init__(self, routes):
        self.routes = routes  # list of (method, url-substring, FakeResponse)
        self.sent: list[tuple[str, str, dict | None]] = []

    def request(self, method, url, *, headers=None, data=None, params=None):
        self.sent.append((method, url, params))
        for i, (m, needle, resp) in enumerate(self.routes):
            q = (params or {}).get("q", "")
            if m == method and (needle in url or needle in q):
                self.routes.pop(i)
                return resp
        raise AssertionError(f"unexpected {method} {url} {params}")


def token_ok(n=1):
    return [("POST", "/services/oauth2/token", FakeResponse(200, {"access_token": f"tok{i}",
                                                                  "instance_url": "https://demo.my.salesforce.com"}))
            for i in range(n)]


MAPPING = parse_mapping({"sources": {
    "offerings": {"label": "Offerings", "object": "Demo_Offering__c", "window_start": "Start_Date__c",
                  "fields": [{"metabase": "id", "api": "Id", "type": "id"}, {"metabase": "name", "api": "Name"},
                             {"metabase": "start_date_c", "api": "Start_Date__c", "type": "date"}]},
    "group_estimates": {"label": "Groups", "object": "Demo_Group__c", "window_start": "Service_Date__c",
                        "fields": [{"metabase": "id", "api": "Id", "type": "id"},
                                   {"api": "Service_Date__c", "type": "date"}]},
    "gomeddo_reservations": {"label": "GoMeddo", "object": "B25__Reservation__c", "window_start": "B25__Start_Date__c",
                             "window_end": "B25__End_Date__c",
                             "resource_type_field": "B25__Resource__r.B25__Resource_Type__r.Name",
                             "fields": [{"api": "Name"}, {"api": "B25__Start_Date__c", "type": "date"},
                                        {"api": "B25__End_Date__c", "type": "date"}]},
    "gomeddo_resources": {"label": "Resources", "object": "B25__Resource__c", "fields": [{"api": "Name"}]},
    "volunteer_occurrences": {"label": "Shifts", "object": "Demo_Shift__c", "connection": "handson",
                              "window_start": "Start__c", "fields": [{"api": "Start__c", "type": "datetime"}]},
    "volunteer_signups": {"label": "Sign-ups", "object": "Demo_Conn__c", "connection": "handson",
                          "count_by": "Shift__c", "fields": [{"api": "Shift__c"}]},
}}, C.SF_MAPPING_EXAMPLE)

WIN = (date(2026, 12, 1), date(2026, 12, 31))
NOW = datetime(2026, 12, 15, 18, 0, tzinfo=timezone.utc)


def rec(i, typ="Demo_Offering__c", stamp="2026-12-10T10:00:00.000+0000", **f):
    return {"attributes": {"type": typ}, "Id": f"a0X{i:015d}", "SystemModstamp": stamp, "Name": f"Demo {i}", **f}


def reader(transport, tmp_path, now=NOW, **http_kw):
    http = SalesforceHttp(Connection("main", "https://demo.my.salesforce.com", "id", "secret"), transport,
                          sleep=http_kw.pop("sleep", lambda s: None), **http_kw)
    return LiveReader(MAPPING, {"main": http}, cache_dir=tmp_path, now=lambda: now), http


# ---------------------------------------------------------------------------
# Can't write: a source scan
# ---------------------------------------------------------------------------
def _write_calls(tree):
    """(function name, method) for every call that names a write method, by string or attribute."""
    found = []

    class V(ast.NodeVisitor):
        stack: list[str] = []

        def visit_FunctionDef(self, node):
            self.stack.append(node.name)
            self.generic_visit(node)
            self.stack.pop()

        def visit_Call(self, node):
            names = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            names += [k.value.value for k in node.keywords
                      if isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)]
            if isinstance(node.func, ast.Attribute):
                names.append(node.func.attr)
            for n in names:
                if str(n).upper() in WRITE_METHODS:
                    found.append((self.stack[-1] if self.stack else "<module>", str(n).upper()))
            self.generic_visit(node)

    V().visit(tree)
    return found


def test_the_package_never_writes_to_salesforce():
    offenders = []
    for path in PACKAGE.glob("*.py"):
        for func, method in _write_calls(ast.parse(path.read_text(encoding="utf-8"))):
            if not (path.name == "live.py" and func == "token" and method == "POST"):
                offenders.append(f"{path.name}:{func}:{method}")
    assert offenders == []


def test_http_wrapper_has_only_get_and_token():
    public = {n for n in vars(SalesforceHttp) if not n.startswith("_")}
    assert public == {"get", "token"}


def _docstrings(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                out.add(id(first.value))
    return out


def test_no_fields_all_in_any_code_string():
    for path in PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = _docstrings(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                # the one place it may appear is the refusal pattern itself
                if "FIELDS(" in node.value.upper() and "refuse" not in node.value.lower():
                    raise AssertionError(f"{path.name}: {node.value!r}")


def test_get_only_reaches_the_data_api(tmp_path):
    _, http = reader(FakeTransport(token_ok()), tmp_path)
    with pytest.raises(SalesforceError):
        http.get("https://elsewhere.example.org/steal")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def test_paging_follows_next_records_url(tmp_path):
    t = FakeTransport(token_ok() + [
        ("GET", "FROM Demo_Offering__c", FakeResponse(200, {"done": False, "records": [rec(1), rec(2)],
                                                            "nextRecordsUrl": "/services/data/v64.0/query/01g-2000"})),
        ("GET", "/query/01g-2000", FakeResponse(200, {"done": True, "records": [rec(3)]})),
    ])
    r, _ = reader(t, tmp_path)
    got = r.offerings(*WIN)
    assert [x["Name"] for x in got] == ["Demo 1", "Demo 2", "Demo 3"]
    assert r.status()["offerings"].ok and r.status()["offerings"].rows == 3
    q = t.sent[1][2]["q"]
    assert q.startswith("SELECT Id, SystemModstamp, Name, Start_Date__c FROM Demo_Offering__c WHERE")
    assert all(m in ("GET", "POST") for m, _, _ in t.sent) and sum(m == "POST" for m, _, _ in t.sent) == 1


def test_token_expiry_gets_a_new_token_once(tmp_path):
    t = FakeTransport(token_ok(2) + [
        ("GET", "FROM Demo_Offering__c", FakeResponse(401, [{"errorCode": "INVALID_SESSION_ID"}])),
        ("GET", "FROM Demo_Offering__c", FakeResponse(200, {"done": True, "records": [rec(1)]})),
    ])
    r, _ = reader(t, tmp_path)
    assert len(r.offerings(*WIN)) == 1
    assert [m for m, _, _ in t.sent] == ["POST", "GET", "POST", "GET"]


def test_refused_sign_in_is_a_plain_error_without_secrets(tmp_path):
    t = FakeTransport([("POST", "/services/oauth2/token", FakeResponse(400, {"error": "invalid_client"}))])
    r, _ = reader(t, tmp_path)
    assert r.offerings(*WIN) == []
    st = r.status()["offerings"]
    assert not st.ok and "refused Roundup's sign-in" in st.message and "secret" not in st.message
    assert "s3cr3t-value" not in repr(Connection("main", "https://x", "id", "s3cr3t-value"))


def test_backs_off_then_stops_near_the_daily_limit(tmp_path):
    slept = []
    t = FakeTransport(token_ok() + [
        ("GET", "FROM Demo_Offering__c", FakeResponse(200, {"done": True, "records": [rec(1)]},
                                                      {"Sforce-Limit-Info": "api-usage=7200/10000"})),
        ("GET", "FROM Demo_Group__c", FakeResponse(200, {"done": True, "records": [rec(2, "Demo_Group__c")]},
                                                   {"Sforce-Limit-Info": "api-usage=9000/10000"})),
    ])
    r, _ = reader(t, tmp_path, sleep=slept.append)
    assert r.offerings(*WIN) and r.group_estimates(*WIN)
    assert slept == [2.0]  # past 70%: slowed down before the second call
    sent = len(t.sent)
    assert r.gomeddo_reservations(*WIN) == []  # past 85%: nothing more is sent today
    assert len(t.sent) == sent
    st = r.status()["gomeddo_reservations"]
    assert not st.ok and "daily Salesforce API allowance" in st.message


def test_limit_exceeded_answer_is_handled(tmp_path):
    t = FakeTransport(token_ok() + [
        ("GET", "FROM Demo_Offering__c", FakeResponse(403, [{"errorCode": "REQUEST_LIMIT_EXCEEDED"}]))])
    r, _ = reader(t, tmp_path)
    assert r.offerings(*WIN) == [] and not r.status()["offerings"].ok


def test_one_object_failing_keeps_its_last_good_copy_and_the_rest_succeed(tmp_path):
    first = FakeTransport(token_ok() + [
        ("GET", "FROM Demo_Offering__c", FakeResponse(200, {"done": True, "records": [rec(1), rec(2)]})),
        ("GET", "FROM Demo_Group__c", FakeResponse(200, {"done": True, "records": [rec(3, "Demo_Group__c")]})),
    ])
    r1, _ = reader(first, tmp_path)
    r1.offerings(*WIN), r1.group_estimates(*WIN)
    later = NOW + timedelta(hours=1)
    second = FakeTransport(token_ok() + [
        ("GET", "FROM Demo_Offering__c", FakeResponse(500, [{"errorCode": "UNKNOWN_EXCEPTION"}])),
        ("GET", "FROM Demo_Group__c", FakeResponse(200, {"done": True, "records": []})),
    ])
    r2, _ = reader(second, tmp_path, now=later)
    kept = r2.offerings(*WIN)
    assert [x["Name"] for x in kept] == ["Demo 1", "Demo 2"]
    st = r2.status()
    assert not st["offerings"].ok and st["offerings"].mark == "⚠" and st["offerings"].as_of.startswith("2026-12-15T18")
    assert len(r2.group_estimates(*WIN)) == 1 and st["offerings"].rows == 2
    assert r2.status()["group_estimates"].ok


def test_incremental_sync_asks_only_for_changes_then_rereads_daily(tmp_path):
    t1 = FakeTransport(token_ok() + [("GET", "FROM Demo_Offering__c", FakeResponse(200, {
        "done": True, "records": [rec(1, stamp="2026-12-10T10:00:00.000+0000"), rec(2, stamp="2026-12-11T09:00:00.000+0000")]}))])
    reader(t1, tmp_path)[0].offerings(*WIN)
    t2 = FakeTransport(token_ok() + [("GET", "SystemModstamp > 2026-12-11T09:00:00.000+0000", FakeResponse(200, {
        "done": True, "records": [rec(2, stamp="2026-12-12T08:00:00.000+0000", Name="Demo 2 moved")]}))])
    got = reader(t2, tmp_path, now=NOW + timedelta(hours=2))[0].offerings(*WIN)
    assert sorted(x["Name"] for x in got) == ["Demo 1", "Demo 2 moved"]
    t3 = FakeTransport(token_ok() + [("GET", "FROM Demo_Offering__c", FakeResponse(200, {"done": True, "records": [rec(2)]}))])
    got = reader(t3, tmp_path, now=NOW + timedelta(hours=30))[0].offerings(*WIN)
    assert "SystemModstamp >" not in t3.sent[1][2]["q"] and len(got) == 1  # a full re-read drops deletions


def test_handson_connection_is_separate_when_configured(tmp_path):
    main_t = FakeTransport(token_ok())
    hoc_t = FakeTransport([("POST", "/services/oauth2/token", FakeResponse(200, {"access_token": "h"})),
                           ("GET", "FROM Demo_Shift__c", FakeResponse(200, {"done": True, "records": [rec(9, "Demo_Shift__c")]})),
                           ("GET", "COUNT(Id)", FakeResponse(200, {"done": True, "records": [
                               {"attributes": {"type": "AggregateResult"}, "Shift__c": "a0X000000000000009", "n": 3}]}))])
    main = SalesforceHttp(Connection("main", "https://main.example.org"), main_t, sleep=lambda s: None)
    hoc = SalesforceHttp(Connection("handson", "https://hoc.example.org"), hoc_t, sleep=lambda s: None)
    r = LiveReader(MAPPING, {"main": main, "handson": hoc}, cache_dir=tmp_path, now=lambda: NOW)
    occ = r.volunteer_occurrences(*WIN)
    assert r.volunteer_signup_counts([o["Id"] for o in occ]) == {"a0X000000000000009": 3}
    assert main_t.sent == [] and all("hoc.example.org" in u for _, u, _ in hoc_t.sent)


def test_as_user_uses_the_signed_in_token_and_never_posts(tmp_path):
    calls = []

    def user_token():
        calls.append(1)
        return f"user{len(calls)}"

    t = FakeTransport([("GET", "FROM Demo_Offering__c", FakeResponse(401, [{"errorCode": "INVALID_SESSION_ID"}])),
                       ("GET", "FROM Demo_Offering__c", FakeResponse(200, {"done": True, "records": [rec(1)]}))])
    http = SalesforceHttp(Connection("main", "https://demo.my.salesforce.com"), t, user_token=user_token)
    r = LiveReader(MAPPING, {"main": http}, cache_dir=tmp_path, now=lambda: NOW)
    assert len(r.offerings(*WIN)) == 1 and len(calls) == 2
    assert all(m == "GET" for m, _, _ in t.sent)


def test_describe_only_for_mapped_objects(tmp_path):
    t = FakeTransport(token_ok() + [("GET", "/sobjects/B25__Reservation__c/describe",
                                     FakeResponse(200, {"name": "B25__Reservation__c", "fields": []}))])
    r, _ = reader(t, tmp_path)
    assert r.describe("B25__Reservation__c")["name"] == "B25__Reservation__c"
    with pytest.raises(Exception, match="isn't in Roundup's mapping"):
        r.describe("Contact")


def test_smoke_prints_counts_and_times_only(tmp_path):
    t = FakeTransport(token_ok() + [
        ("GET", "FROM Demo_Offering__c", FakeResponse(200, {"done": True, "records": [rec(1, Name="Invented Person")]})),
        ("GET", "FROM B25__Reservation__c", FakeResponse(200, {"done": True, "records": []})),
        ("GET", "FROM Demo_Group__c", FakeResponse(200, {"done": True, "records": []})),
        ("GET", "FROM B25__Reservation__c", FakeResponse(200, {"done": True, "records": []})),
        ("GET", "FROM B25__Resource__c", FakeResponse(200, {"done": True, "records": []})),
        ("GET", "FROM Demo_Shift__c", FakeResponse(200, {"done": True, "records": []})),
    ])
    r, _ = reader(t, tmp_path)
    lines = smoke.run(r, date(2026, 12, 15))
    text = "\n".join(lines)
    assert "Offerings: 1 rows" in text and "Invented Person" not in text


def test_live_module_names_no_secret_values():
    text = (PACKAGE / "live.py").read_text(encoding="utf-8") + (PACKAGE / "settings.py").read_text(encoding="utf-8")
    assert "my.salesforce.com/" not in text.replace("<my-domain>.my.salesforce.com", "")
    assert live.RequestsTransport  # the real transport exists, but no test uses it
